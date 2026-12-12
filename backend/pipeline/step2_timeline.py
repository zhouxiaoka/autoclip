"""
Step 2: 时间线提取 - 为大纲中的每个话题定位具体时间区间
"""
import json
import math
import re
from typing import List, Dict, Any, Optional
from pathlib import Path
from collections import defaultdict, Counter

# 导入依赖
from ..utils.llm_client import LLMClient
from ..utils.text_processor import TextProcessor
from .quality import to_seconds, to_srt_time, save_report
from .failures import PipelineFailure, http_status_of, timeline_failure_from_report
from ..core.shared_config import PROMPT_FILES, METADATA_DIR
from ..core.llm_degrade import chunk_call_budget

from backend.core.llm_telemetry import sanitize_exception_text
from backend.core.failure_logging import failure_logger, chunk_failure_context

logger = failure_logger(__name__)

class TimelineExtractor:
    """从大纲和SRT字幕中提取精确时间线"""
    
    def __init__(self, metadata_dir: Path = None, prompt_files: Dict = None):
        self.llm_client = LLMClient()
        self.text_processor = TextProcessor()
        
        # 使用传入的metadata_dir或默认值
        if metadata_dir is None:
            metadata_dir = METADATA_DIR
        self.metadata_dir = metadata_dir
        
        # 加载提示词
        prompt_files_to_use = prompt_files if prompt_files is not None else PROMPT_FILES
        self.prompt_files = prompt_files_to_use
        with open(prompt_files_to_use['timeline'], 'r', encoding='utf-8') as f:
            self.timeline_prompt = f.read()
            
        # SRT块的目录
        self.srt_chunks_dir = self.metadata_dir / "step1_srt_chunks"
        self.timeline_chunks_dir = self.metadata_dir / "step2_timeline_chunks"
        self.llm_raw_output_dir = self.metadata_dir / "step2_llm_raw_output"

    def extract_timeline(
        self,
        outlines: List[Dict],
        *,
        chunk_budgets: Optional[Dict] = None,
        use_shard_cache: bool = True,
    ) -> List[Dict]:
        """
        提取话题时间区间。
        新版特性：
        - 基于预先分块的SRT
        - 按块批量处理
        - 缓存原始LLM响应，避免重复调用
        - 保存每个块的处理结果作为中间文件，增强健壮性
        """
        logger.info("开始提取话题时间区间...")
        # Counts and stable codes only: safe to share without subtitles, keys or paths.
        self.extraction_report = {"topics": len(outlines), "chunks": [], "parsed": 0, "output": 0}
        self._stamp_weak_local_timeline()
        # Clear this stage's previous-run result before any early failure.
        save_report({"step2": {"input": 0, "output": 0, "dropped": [], "merged": [],
                               "extended": 0, "trimmed": 0},
                     "step2_extraction": self.extraction_report}, self.metadata_dir)
        
        if not outlines:
            logger.warning("大纲数据为空，无法提取时间线。")
            save_report({"step2_extraction": self.extraction_report}, self.metadata_dir)
            return []

        if not self.srt_chunks_dir.exists():
            logger.error("SRT块目录不存在。请先运行Step 1。")
            self.extraction_report["chunks"] = [{"outcome": "missing_subtitles"}]
            save_report({"step2_extraction": self.extraction_report}, self.metadata_dir)
            return []

        # 1. 创建本步骤需要的目录
        self.timeline_chunks_dir.mkdir(parents=True, exist_ok=True)
        self.llm_raw_output_dir.mkdir(parents=True, exist_ok=True)

        # 时长画像追加到提示词（覆盖提示词里写死的 90 秒 / 3–6 分钟）
        from .quality import load_profile
        profile = load_profile(self.metadata_dir)
        timeline_prompt = self.timeline_prompt + (profile.prompt_hint() if profile else "")

        # 2. 按 chunk_index 对所有大纲进行分组
        outlines_by_chunk = defaultdict(list)
        for outline in outlines:
            chunk_index = outline.get('chunk_index')
            if chunk_index is not None:
                outlines_by_chunk[chunk_index].append(outline)
            else:
                self.extraction_report["chunks"].append({"outcome": "missing_subtitles", "topics": 1})
                logger.warning("  > 话题缺少 chunk_index，将被跳过。")

        all_timeline_data = []
        current_srt_entries = []
        # 3. 每个块独立调用模型（并行），结果按块顺序合并，并存为独立的JSON文件
        import threading
        from .concurrency import map_chunks
        from . import shard_cache
        parse_lock = threading.Lock()
        if chunk_budgets is None:
            chunk_budgets = {}
        call, cache_route = shard_cache.pin_call_route(self.llm_client.call_with_retry)

        @chunk_failure_context("step2_timeline")
        def timeline_chunk(item):
            # Keep each ledger across whole-extraction retries, including workers.
            with chunk_call_budget(chunk_budgets.get(item[0])) as budget:
                chunk_budgets[item[0]] = budget
                return extract_chunk(item)

        def extract_chunk(item):
            chunk_index, chunk_outlines = item
            srt_entries, parsed = [], []
            logger.info(f"处理块 {chunk_index}，其中包含 {len(chunk_outlines)} 个话题...")
            chunk_report = {"index": chunk_index, "topics": len(chunk_outlines),
                            "attempts": 0, "outcome": "missing_subtitles"}
            
            # 结果文件只用于诊断；本次返回值仅由本次验证成功的块组成
            chunk_output_path = self.timeline_chunks_dir / f"chunk_{chunk_index}.json"

            from backend.core.job_budget import JobDurationExceeded
            from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted, checkpoint
            stop_errors = (JobStopped, ProjectDeleted, ServiceRestarted, JobDurationExceeded)

            try:
                cache_generation = shard_cache.generation(self.metadata_dir)
                # 首先加载对应的SRT块文件，无论是否使用缓存都需要这些信息
                srt_chunk_path = self.srt_chunks_dir / f"chunk_{chunk_index}.json"
                if not srt_chunk_path.exists():
                    logger.warning("  > 找不到对应的SRT块文件，跳过整个块。")
                    return chunk_report, srt_entries, parsed
                
                with open(srt_chunk_path, 'r', encoding='utf-8') as f:
                    srt_chunk_data = json.load(f)

                if not srt_chunk_data:
                    logger.warning("  > SRT块文件为空，跳过整个块。")
                    return chunk_report, srt_entries, parsed

                srt_entries = srt_chunk_data
                llm_cache_path = self.llm_raw_output_dir / f"chunk_{chunk_index}.txt"
                cached = llm_cache_path.exists()
                if cached:
                    from backend.services.studio.pipeline_resume import model_matches, read_stamp

                    stamp = read_stamp(self.metadata_dir)
                    if stamp is not None and not model_matches(stamp, self.prompt_files):
                        cached = False
                chunk_report["source"] = "cache" if cached else "model"

                from backend.core import llm_usage
                from backend.core.llm_degrade import fail_fast_on_timeout, single_attempt_cap
                from backend.core.result_retry import MAX_ATTEMPTS
                from backend.core.upstream_errors import classify_exception
                from .step1_outline import (
                    _TRUNCATED_FINISH_REASONS,
                    is_splittable_chunk_error,
                )

                outline_payload = [{"title": o.get("title"), "subtopics": o.get("subtopics")} for o in chunk_outlines]

                def _format_srt_entries(entries: List[Dict[str, Any]]) -> str:
                    return "\n\n".join(
                        f"{sub['index']}\n{sub['start_time']} --> {sub['end_time']}\n{sub['text']}"
                        for sub in entries
                    )

                def _split_srt_entries(entries: List[Dict[str, Any]]) -> Optional[tuple[List[Dict[str, Any]], List[Dict[str, Any]]]]:
                    if len(entries) < 8:
                        return None
                    mid = len(entries) // 2
                    overlap = 2
                    left = entries[:min(len(entries), mid + overlap)]
                    right = entries[max(0, mid - overlap):]
                    if len(left) >= len(entries) or len(right) >= len(entries):
                        return None
                    return left, right

                def cached_validate(value):
                    if (
                        not isinstance(value, list)
                        or not value
                        or not all(isinstance(item, dict) for item in value)
                    ):
                        raise ValueError('cached timeline is invalid')
                    required = {'outline', 'start_time', 'end_time', 'chunk_index'}
                    for item in value:
                        if not required.issubset(item):
                            raise ValueError('cached timeline fields are missing')
                        if (
                            not isinstance(item['outline'], str)
                            or not item['outline'].strip()
                            or type(item['chunk_index']) is not int
                            or item['chunk_index'] != chunk_index
                            or not isinstance(item['start_time'], str)
                            or not isinstance(item['end_time'], str)
                            or not self._validate_time_format(item['start_time'])
                            or not self._validate_time_format(item['end_time'])
                            or self._timeline_seconds(item['end_time'])
                            <= self._timeline_seconds(item['start_time'])
                        ):
                            raise ValueError('cached timeline fields are invalid')
                    return value

                def _run_srt_slice(
                    entries: List[Dict[str, Any]],
                    *,
                    use_cache: bool,
                    depth: int,
                    slice_label: str,
                ) -> tuple[List[Dict[str, Any]], Optional[dict], bool]:
                    slice_start = entries[0]['start_time']
                    slice_end = entries[-1]['end_time']
                    srt_text = _format_srt_entries(entries)
                    input_data = {"outline": outline_payload, "srt_text": srt_text}
                    shard_key = shard_cache.make_key(
                        engine='legacy_step2',
                        engine_version=1,
                        source=srt_chunk_data,
                        prompt=timeline_prompt,
                        payload=input_data,
                        window={
                            'chunk_index': chunk_index,
                            'depth': depth,
                            'slice_label': slice_label,
                            'content_hash': shard_cache.digest(entries),
                        },
                        route=cache_route,
                        generation=cache_generation,
                    )

                    shard_cached = (
                        shard_cache.load(
                            self.metadata_dir,
                            shard_key,
                            validate=cached_validate,
                        )
                        if use_shard_cache
                        else None
                    )
                    if shard_cached is not None:
                        chunk_report["source"] = "cache"
                        chunk_report["outcome"] = "parsed"
                        return shard_cached, None, True

                    halves = _split_srt_entries(entries) if (not use_cache and depth < 1 and len(srt_text) >= 800) else None
                    can_split = halves is not None
                    attempts = 1 if (use_cache or depth > 0) else MAX_ATTEMPTS
                    slice_failure: Optional[dict] = None

                    def _split_and_merge() -> tuple[List[Dict[str, Any]], Optional[dict], bool]:
                        assert halves is not None
                        left_items, left_fail, left_complete = _run_srt_slice(
                            halves[0], use_cache=False, depth=depth + 1, slice_label=f"{slice_label}_a"
                        )
                        right_items, right_fail, right_complete = _run_srt_slice(
                            halves[1], use_cache=False, depth=depth + 1, slice_label=f"{slice_label}_b"
                        )
                        merged: List[Dict[str, Any]] = []
                        seen_keys: set[tuple[str, str, str]] = set()
                        for entry in left_items + right_items:
                            key = (
                                str(entry.get("outline") or ""),
                                str(entry.get("start_time") or ""),
                                str(entry.get("end_time") or ""),
                            )
                            if key not in seen_keys:
                                seen_keys.add(key)
                                merged.append(entry)
                        if merged:
                            return merged, None, left_complete and right_complete
                        return [], (left_fail or right_fail), False

                    for retry_count in range(attempts):
                        checkpoint()
                        raw_response = ""
                        try:
                            chunk_report["attempts"] += 1
                            if use_cache:
                                raw_response = llm_cache_path.read_text(encoding='utf-8')
                            else:
                                llm_usage.set_last_finish_reason(None)
                                try:
                                    with fail_fast_on_timeout(can_split), single_attempt_cap(depth > 0):
                                        raw_response = call(timeline_prompt, input_data)
                                except stop_errors:
                                    raise
                                except Exception as call_error:
                                    if can_split and is_splittable_chunk_error(call_error):
                                        logger.warning(
                                            "块 %s 时间线提取触发超时或超长（%d条/%d字），拆分为两半重试",
                                            chunk_index, len(entries), len(srt_text),
                                        )
                                        merged, split_fail, complete = _split_and_merge()
                                        if merged:
                                            return merged, None, complete
                                        if split_fail:
                                            return [], split_fail, False
                                    # The client already retries transport failures. Do not
                                    # multiply its request budget by the JSON repair loop.
                                    from backend.core.llm_retry import studio_code_for
                                    from backend.core.upstream_errors import http_error_parts
                                    info = classify_exception(call_error)
                                    status, _body = http_error_parts(call_error)
                                    if status is None:
                                        status = http_status_of(call_error)
                                    slice_failure = {
                                        "outcome": "call_failed",
                                        "error_code": studio_code_for(info.error_type, status),
                                        "upstream_error_type": info.error_type.value,
                                    }
                                    if status is not None:
                                        slice_failure["http_status"] = status
                                    logger.error("块 %s 模型调用失败: %s", chunk_index, sanitize_exception_text(call_error))
                                    break
                                if raw_response:
                                    cache_file = self.llm_raw_output_dir / f"chunk_{slice_label}_attempt_{retry_count}.txt"
                                    cache_file.write_text(raw_response, encoding='utf-8')
                            if not raw_response:
                                if (
                                    not use_cache
                                    and can_split
                                    and llm_usage.last_finish_reason() in _TRUNCATED_FINISH_REASONS
                                ):
                                    logger.warning(
                                        "块 %s 时间线返回空截断响应（%d条/%d字），拆分为两半重试",
                                        chunk_index, len(entries), len(srt_text),
                                    )
                                    merged, split_fail, complete = _split_and_merge()
                                    if merged:
                                        return merged, None, complete
                                    if split_fail:
                                        return [], split_fail, False
                                chunk_report["outcome"] = "empty_response"
                                logger.warning("块 %s 响应为空，跳过", chunk_index)
                                break
                            with parse_lock:  # the parser reports through instance state
                                parsed_items = self._parse_and_validate_response(
                                    raw_response, slice_start, slice_end, chunk_index
                                )
                                chunk_report.update(self._last_parse_diagnostics)
                            if parsed_items:
                                if use_shard_cache:
                                    shard_cache.store(
                                        self.metadata_dir,
                                        shard_key,
                                        parsed_items,
                                        validate=cached_validate,
                                    )
                                return parsed_items, None, True
                            if (
                                not use_cache
                                and can_split
                                and llm_usage.last_finish_reason() in _TRUNCATED_FINISH_REASONS
                            ):
                                logger.warning(
                                    "块 %s 时间线输出被截断（%d条/%d字），拆分为两半重试",
                                    chunk_index, len(entries), len(srt_text),
                                )
                                merged, split_fail, complete = _split_and_merge()
                                if merged:
                                    return merged, None, complete
                                if split_fail:
                                    return [], split_fail, False
                                break
                            input_data['additional_instruction'] = (
                                "仅返回有效 JSON 数组，使用英文双引号；起止时间必须引用当前字幕块，结束晚于开始。"
                            )
                        except stop_errors:
                            raise
                        except Exception as parse_error:
                            chunk_report["outcome"] = "chunk_error"
                            logger.error("块 %s 第 %s 次解析失败: %s", chunk_index, retry_count + 1, sanitize_exception_text(parse_error))
                        if retry_count == attempts - 1:
                            self._save_debug_response(raw_response, chunk_index, "final_parse_failure")
                            logger.warning("块 %s 无有效时间线%s", chunk_index, "（缓存无效）" if use_cache else "")
                    return [], slice_failure, False

                root_input = {
                    "outline": outline_payload,
                    "srt_text": _format_srt_entries(srt_chunk_data),
                }
                root_shard_key = shard_cache.make_key(
                    engine='legacy_step2',
                    engine_version=1,
                    source=srt_chunk_data,
                    prompt=timeline_prompt,
                    payload=root_input,
                    window={
                        'chunk_index': chunk_index,
                        'depth': 0,
                        'slice_label': str(chunk_index),
                        'content_hash': shard_cache.digest(srt_chunk_data),
                    },
                    route=cache_route,
                    generation=cache_generation,
                )
                parsed_items, failure_info, complete = _run_srt_slice(
                    srt_chunk_data, use_cache=cached, depth=0, slice_label=str(chunk_index)
                )
                if parsed_items:
                    from backend.core.job_budget import touch_clip_job_progress
                    touch_clip_job_progress()
                    chunk_report["outcome"] = "parsed"
                    parsed = parsed_items
                    if use_shard_cache and complete:
                        shard_cache.store(
                            self.metadata_dir,
                            root_shard_key,
                            parsed_items,
                            validate=cached_validate,
                        )
                    try:
                        chunk_output_path.write_text(
                            json.dumps(parsed_items, ensure_ascii=False, indent=2), encoding='utf-8'
                        )
                    except Exception as write_error:
                        logger.warning("块 %s 诊断结果写入失败: %s", chunk_index, sanitize_exception_text(write_error))
                elif failure_info:
                    chunk_report.update(failure_info)

            except stop_errors:
                raise
            except Exception as e:
                chunk_report["outcome"] = "chunk_error"
                logger.error(f"  > 处理块 {chunk_index} 时出错: {sanitize_exception_text(e)}")
                return chunk_report, srt_entries, parsed
            return chunk_report, srt_entries, parsed

        for chunk_report, srt_entries, parsed in map_chunks(timeline_chunk, outlines_by_chunk.items()):
            self.extraction_report["chunks"].append(chunk_report)
            current_srt_entries.extend(srt_entries)
            all_timeline_data.extend(parsed)
        
        logger.info("本次成功提取 %s 个话题。", len(all_timeline_data))
        self.extraction_report["parsed"] = len(all_timeline_data)

        # 最终排序：在返回所有结果前，按开始时间进行全局排序
        if all_timeline_data:
            logger.info("按开始时间对所有话题进行最终排序...")
            try:
                # 使用 text_processor 将时间字符串转换为秒数以便正确排序
                all_timeline_data.sort(key=lambda x: self.text_processor.time_to_seconds(x['start_time']))
                logger.info("排序完成。")
                
                # 为所有片段按时间顺序分配固定的ID
                logger.info("为所有片段按时间顺序分配固定ID...")
                for i, timeline_item in enumerate(all_timeline_data):
                    timeline_item['id'] = str(i + 1)
                logger.info(f"已为 {len(all_timeline_data)} 个片段分配了固定ID（1-{len(all_timeline_data)}）")
                
            except Exception as e:
                logger.error(f"对最终结果排序时出错: {sanitize_exception_text(e)}。返回未排序的结果。")

        # 5. 程序化校正：对齐字幕边界 / 时长上下限 / 去重合并（docs/QUALITY_AND_PUBLISH_PLAN.md 线 1-B）
        if all_timeline_data:
            try:
                from .quality import SHORT_MIN_CLIP_SEC, profile_from_srt, refine_timeline
                import dataclasses
                srt_entries = sorted(current_srt_entries, key=lambda cue: to_seconds(cue["start_time"]))
                effective_profile = profile or profile_from_srt(srt_entries)
                refined, report = refine_timeline(all_timeline_data, srt_entries, effective_profile)
                if not refined and (len(all_timeline_data) >= 2 or profile is None) and effective_profile.min_clip_sec > SHORT_MIN_CLIP_SEC:
                    relaxed = dataclasses.replace(effective_profile, min_clip_sec=SHORT_MIN_CLIP_SEC)
                    refined, report = refine_timeline(all_timeline_data, srt_entries, relaxed)
                    if refined:
                        report["relaxed_min_clip_sec"] = SHORT_MIN_CLIP_SEC
                        logger.info(
                            "时间线校正放宽最短时长 %ss → %ss，保留 %d 段",
                            effective_profile.min_clip_sec, SHORT_MIN_CLIP_SEC, len(refined),
                        )
                save_report({"step2": report}, self.metadata_dir)
                self.extraction_report["minimum_seconds"] = report["profile"]["min_clip_sec"]
                self.extraction_report["total_seconds"] = report["profile"]["total_sec"]
                self.extraction_report["filtered"] = len(report["dropped"])
                logger.info(
                    f"时间线校正: {report['input']} → {report['output']} 段，"
                    f"合并 {len(report['merged'])}，丢弃 {len(report['dropped'])}，"
                    f"延长 {report['extended']}，截断 {report['trimmed']}，"
                    f"吸附偏移 p90={report.get('snap_offset_p90', 0)}s"
                )
                all_timeline_data = refined
            except Exception as e:  # noqa: BLE001
                logger.error("时间线校正失败: %s", sanitize_exception_text(e))
                self.extraction_report["refinement_failed"] = True
                save_report({"step2_extraction": self.extraction_report}, self.metadata_dir)
                raise PipelineFailure("ANALYZE", "时间线字幕边界校正失败，本次未导出未经校验的片段。",
                                      "原素材已保留，请提交失败阶段反馈以便排查。", code="unexpected") from e

        self.extraction_report["output"] = len(all_timeline_data)
        save_report({"step2_extraction": self.extraction_report}, self.metadata_dir)
        return all_timeline_data

    def _stamp_weak_local_timeline(self) -> None:
        """Record only a boolean. Model id and base URL stay off the shared report."""
        from backend.core.weak_local_timeline import note_weak_local_timeline

        getter = getattr(self.llm_client, "get_current_provider_info", None)
        info = None
        if callable(getter):
            try:
                info = getter()
            except Exception:  # noqa: BLE001 - identity must not turn a timeline run into an unexpected failure
                info = None
        note_weak_local_timeline(self.extraction_report, info)
        
    def _parse_and_validate_response(self, response: str, chunk_start: str, chunk_end: str, chunk_index: int) -> List[Dict]:
        """增强的解析LLM的批量响应、验证并调整时间"""
        validated_items = []
        reasons = Counter()
        self._last_parse_diagnostics = {"outcome": "invalid_response", "rejected": reasons}
        
        # 保存原始响应用于调试
        self._save_debug_response(response, chunk_index, "original_response")
        
        try:
            # 尝试解析JSON
            parsed_response = self.llm_client.parse_json_response(response)
            # Compatible endpoints sometimes retain the input envelope or omit
            # the array around one topic. Accept only unambiguous known shapes.
            if isinstance(parsed_response, dict):
                arrays = [
                    parsed_response[key]
                    for key in ("timeline", "timelines", "outline", "clips", "segments", "topics", "items", "results", "highlights", "data")
                    if isinstance(parsed_response.get(key), list)
                ]
                if len(arrays) == 1:
                    parsed_response = arrays[0]
                elif not arrays and (
                    (
                        any(k in parsed_response for k in ("start_time", "start", "begin_time", "begin", "from"))
                        and any(k in parsed_response for k in ("end_time", "end", "finish_time", "to"))
                    )
                    or any(k in parsed_response for k in ("time_range", "timestamps", "time"))
                ):
                    parsed_response = [parsed_response]
            
            if not isinstance(parsed_response, list):
                reasons["invalid_container"] += 1
                logger.warning(f"  > 块 {chunk_index} LLM返回的不是一个列表")
                self._save_debug_response(f"类型: {type(parsed_response)}, 内容: {parsed_response}", chunk_index, "not_list")
                return []
            self._last_parse_diagnostics["outcome"] = "no_valid_ranges"
            if not parsed_response:
                reasons["empty_array"] += 1
            
            for raw_item in parsed_response:
                if not isinstance(raw_item, dict):
                    reasons["non_object"] += 1
                    continue
                timeline_item = dict(raw_item)
                # Some models preserve the input title or use common alias keys.
                if 'outline' not in timeline_item:
                    for alias in ('title', 'topic', 'name', 'summary'):
                        if isinstance(timeline_item.get(alias), str) and timeline_item[alias].strip():
                            timeline_item['outline'] = timeline_item[alias]
                            break
                if 'start_time' not in timeline_item:
                    for alias in ('start', 'begin_time', 'begin', 'from'):
                        if alias in timeline_item and timeline_item[alias] is not None:
                            timeline_item['start_time'] = timeline_item[alias]
                            break
                if 'end_time' not in timeline_item:
                    for alias in ('end', 'finish_time', 'to'):
                        if alias in timeline_item and timeline_item[alias] is not None:
                            timeline_item['end_time'] = timeline_item[alias]
                            break
                if ('start_time' not in timeline_item or 'end_time' not in timeline_item):
                    span = timeline_item.get('time_range') or timeline_item.get('timestamps') or timeline_item.get('time')
                    if isinstance(span, (list, tuple)) and len(span) == 2:
                        timeline_item.setdefault('start_time', span[0])
                        timeline_item.setdefault('end_time', span[1])
                    elif isinstance(span, str):
                        parts = re.split(r'\s*(?:-->|->|~|—|–|-)\s*', span.strip(), maxsplit=1)
                        if len(parts) == 2:
                            timeline_item.setdefault('start_time', parts[0])
                            timeline_item.setdefault('end_time', parts[1])
                if 'outline' not in timeline_item or 'start_time' not in timeline_item or 'end_time' not in timeline_item:
                    reasons["missing_fields"] += 1
                    logger.warning("  > LLM返回的JSON对象格式不正确")
                    continue
                
                # 将 chunk_index 添加回对象中，以便后续步骤使用
                timeline_item['chunk_index'] = chunk_index
                
                # 验证和调整时间范围
                try:
                    # 验证时间格式
                    if not self._validate_time_format(timeline_item['start_time']):
                        reasons["invalid_time"] += 1
                        logger.warning("  > 话题开始时间格式不正确")
                        continue
                    
                    if not self._validate_time_format(timeline_item['end_time']):
                        reasons["invalid_time"] += 1
                        logger.warning("  > 话题结束时间格式不正确")
                        continue
                    
                    start_sec = self._timeline_seconds(timeline_item['start_time'])
                    end_sec = self._timeline_seconds(timeline_item['end_time'])
                    chunk_start_sec = to_seconds(chunk_start)
                    chunk_end_sec = to_seconds(chunk_end)
                    start_sec = max(start_sec, chunk_start_sec)
                    end_sec = min(end_sec, chunk_end_sec)
                    if end_sec <= start_sec:
                        reasons["outside_chunk_or_reversed"] += 1
                        logger.warning("  > 时间区间倒序或不在当前字幕块内，跳过")
                        continue
                    # Normalize before downstream sorting: .5 means half a second,
                    # not five milliseconds, and MM:SS must gain the hours field.
                    timeline_item['start_time'] = to_srt_time(start_sec)
                    timeline_item['end_time'] = to_srt_time(end_sec)

                    logger.info("  > 定位成功 response_length=%s", len(response))
                    validated_items.append(timeline_item)
                except Exception as e:
                    reasons["invalid_time"] += 1
                    logger.error(f"  > 验证单个时间戳时出错: {sanitize_exception_text(e)}")
                    continue
            
            return validated_items

        except Exception as e:
            reasons["malformed_json"] += 1
            logger.error(f"  > 块 {chunk_index} 解析LLM响应时出错: {sanitize_exception_text(e)}")
            # 保存详细的错误信息
            error_info = {
                "error": sanitize_exception_text(e),
                "error_type": type(e).__name__,
                "response_length": len(response),
                "chunk_index": chunk_index,
                "chunk_start": chunk_start,
                "chunk_end": chunk_end
            }
            import json
            self._save_debug_response(json.dumps(error_info, indent=2, ensure_ascii=False), chunk_index, "parse_error")
            return []

    @staticmethod
    def _timeline_seconds(value: Any) -> float:
        if isinstance(value, bool):
            raise ValueError("boolean is not a timestamp")
        if isinstance(value, (int, float)):
            result = float(value)
        elif isinstance(value, str):
            value = value.strip()
            if value.endswith(('s', 'S')) and re.fullmatch(r'\d+(?:[.,]\d+)?[sS]', value):
                value = value[:-1]
            # Normalize fractional precision beyond 3 digits (e.g. 00:01:23.456789 -> 00:01:23.456).
            value = re.sub(r'([,.]\d{3})\d+$', r'\1', value)
            if re.fullmatch(r'\d+(?:[.,]\d{1,3})?', value):
                result = float(value.replace(',', '.'))
            elif re.fullmatch(r'\d+:[0-5]\d(?:[,.]\d{1,3})?', value):
                result = to_seconds(value)
            elif re.fullmatch(r'\d+:[0-5]\d:[0-5]\d(?:[,.]\d{1,3})?', value):
                result = to_seconds(value)
            else:
                raise ValueError("invalid timestamp")
        else:
            raise ValueError("invalid timestamp type")
        if not math.isfinite(result) or result < 0:
            raise ValueError("invalid timestamp range")
        return result

    def _validate_time_format(self, time_str: Any) -> bool:
        try:
            self._timeline_seconds(time_str)
            return True
        except (ValueError, TypeError):
            return False


    def _save_debug_response(self, response: str, chunk_index: int, error_type: str) -> None:
        """仅保存响应长度，调试日志不得包含模型正文。"""
        try:
            debug_dir = self.metadata_dir / "debug_responses"
            debug_dir.mkdir(parents=True, exist_ok=True)
            debug_file = debug_dir / f"chunk_{chunk_index}_{error_type}.txt"
            with open(debug_file, 'w', encoding='utf-8') as f:
                f.write(f"response_length={len(response)}\n")
            logger.info("调试响应已保存 length=%s", len(response))
        except Exception as e:
            logger.error(f"保存调试响应失败: {sanitize_exception_text(e)}")

    def save_timeline(self, timeline_data: List[Dict], output_path: Optional[Path] = None) -> Path:
        """
        保存时间区间数据
        """
        if output_path is None:
            output_path = METADATA_DIR / "step2_timeline.json"
        
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(timeline_data, f, ensure_ascii=False, indent=2)
            
        logger.info("时间数据已保存")
        return output_path


def run_step2_timeline(outline_path: Path, metadata_dir: Path = None, output_path: Optional[Path] = None, prompt_files: Dict = None) -> List[Dict]:
    """
    运行Step 2: 时间点提取
    """
    if metadata_dir is None:
        metadata_dir = METADATA_DIR
        
    extractor = TimelineExtractor(metadata_dir, prompt_files)
    
    # 加载大纲
    with open(outline_path, 'r', encoding='utf-8') as f:
        outlines = json.load(f)

    from backend.core.result_retry import MAX_ATTEMPTS, classify_for_retry

    if output_path is None:
        output_path = metadata_dir / "step2_timeline.json"

    last_failure = None
    chunk_budgets = {}
    for attempt in range(MAX_ATTEMPTS):
        timeline_data = extractor.extract_timeline(
            outlines,
            chunk_budgets=chunk_budgets,
            use_shard_cache=attempt == 0,
        )
        extractor.save_timeline(timeline_data, output_path)
        if timeline_data:
            return timeline_data
        last_failure = timeline_failure_from_report(len(outlines), extractor.extraction_report)
        kind, retryable = classify_for_retry(last_failure)
        # invalid_response already used its budget in the per-chunk JSON loop.
        if kind != "timeline_empty" or not retryable or attempt >= MAX_ATTEMPTS - 1:
            raise last_failure
        for cached in extractor.llm_raw_output_dir.glob("chunk_*.txt"):
            cached.unlink(missing_ok=True)
    raise last_failure
