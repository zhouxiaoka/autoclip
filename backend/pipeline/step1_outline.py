"""
Step 1: 大纲提取 - 从转写文本中提取结构性大纲
"""
import json
import re
from typing import List, Dict, Any, Optional
from pathlib import Path

# 导入依赖
from ..utils.llm_client import LLMClient
from ..utils.text_processor import TextProcessor
from ..core.shared_config import PROMPT_FILES, METADATA_DIR
from .failures import (
    MODEL_CALL_MESSAGES,
    PipelineFailure, HINT_CHECK_LLM, HINT_SUBTITLE, looks_like_llm_setup_error, llm_key_failure,
    http_status_of, model_call_error_code,
)

from backend.core.llm_telemetry import sanitize_exception_text, log_safe_exception
from backend.core.failure_logging import failure_logger, chunk_failure_context

logger = failure_logger(__name__)

_MIN_SPLIT_CHARS = 800
_MIN_SPLIT_HALF_CHARS = 100
_MAX_SPLIT_DEPTH = 1
_CONTEXT_TOO_LONG_TOKENS = (
    "context_length_exceeded",
    "maximum context length",
    "too many tokens",
    "prompt is too long",
    "request too large",
    "payload too large",
    "input length",
    "context window",
)


_NON_SPLITTABLE_UPSTREAM_TYPES = frozenset({
    "invalid_key",
    "insufficient_quota",
    "permission_denied",
    "model_not_found",
    "bad_endpoint",
})
_TRUNCATED_FINISH_REASONS = frozenset({"length", "max_tokens", "max_output_tokens"})


def is_splittable_chunk_error(exc: BaseException) -> bool:
    """True when an LLM call failed due to timeout, truncation, or oversized context."""
    from backend.core.job_budget import JobDurationExceeded
    from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception, http_error_parts

    if isinstance(exc, (JobStopped, ProjectDeleted, ServiceRestarted, JobDurationExceeded)):
        return False
    info = classify_exception(exc)
    if info.error_type.value in _NON_SPLITTABLE_UPSTREAM_TYPES:
        return False
    if isinstance(exc, TimeoutError):
        return True
    if info.error_type in {UpstreamErrorType.TIMEOUT, UpstreamErrorType.OUTPUT_TRUNCATED}:
        return True
    status, body = http_error_parts(exc)
    if status is None:
        status = http_status_of(exc)
    if status == 413:
        return True
    haystack = f"{type(exc).__name__} {exc} {body}".lower()
    return any(tok in haystack for tok in _CONTEXT_TOO_LONG_TOKENS)


def _split_chunk_text(text: str) -> Optional[tuple[str, str]]:
    if len(text) < _MIN_SPLIT_CHARS:
        return None
    mid = len(text) // 2
    lo = len(text) // 4
    hi = (len(text) * 3) // 4
    left_nl = text.rfind("\n", lo, mid + 1)
    right_nl = text.find("\n", mid, hi + 1)
    if left_nl != -1 and right_nl != -1:
        cut = left_nl if (mid - left_nl) <= (right_nl - mid) else right_nl
    elif left_nl != -1:
        cut = left_nl
    elif right_nl != -1:
        cut = right_nl
    else:
        cut = mid
    first = text[:cut].strip()
    second = text[cut:].strip()
    if len(first) < _MIN_SPLIT_HALF_CHARS or len(second) < _MIN_SPLIT_HALF_CHARS:
        return None
    return first, second

class OutlineExtractor:
    """大纲提取器（重构版）"""
    
    def __init__(self, metadata_dir: Path = None, prompt_files: Dict = None):
        self.llm_client = LLMClient()
        self.text_processor = TextProcessor()
        
        # 使用传入的metadata_dir或默认值
        if metadata_dir is None:
            metadata_dir = METADATA_DIR
        self.metadata_dir = metadata_dir
        
        # 使用传入的prompt_files或默认值
        if prompt_files is None:
            prompt_files = PROMPT_FILES
        
        # 加载提示词
        with open(prompt_files['outline'], 'r', encoding='utf-8') as f:
            self.outline_prompt = f.read()
            
        # 创建用于存放中间文本块的目录
        self.chunks_dir = self.metadata_dir / "step1_chunks"
        self.chunks_dir.mkdir(parents=True, exist_ok=True)
        # 创建用于存放中间SRT块的目录
        self.srt_chunks_dir = self.metadata_dir / "step1_srt_chunks"
        self.srt_chunks_dir.mkdir(parents=True, exist_ok=True)

    def extract_outline(self, srt_path: Path) -> List[Dict]:
        """
        从SRT文件提取视频大纲
        
        Args:
            srt_path: SRT文件路径
            
        Returns:
            视频大纲列表
        """
        logger.info("开始提取视频大纲...")
        
        # 1. 解析SRT文件。空字幕 / 解析失败必须让流水线失败，不能静默返回 [] 让后面跑成 0 切片
        try:
            srt_data = self.text_processor.parse_srt(srt_path)
        except Exception as e:
            logger.error(f"解析SRT文件失败: {sanitize_exception_text(e)}")
            raise PipelineFailure("SUBTITLE", f"字幕文件无法解析：{sanitize_exception_text(e)}", HINT_SUBTITLE) from e
        if not srt_data:
            logger.warning("SRT文件为空或解析失败")
            raise PipelineFailure("SUBTITLE", "字幕文件为空，没有可分析的文本。", HINT_SUBTITLE, code="transcription_empty")
            
        # 1.5 时长画像：短视频不能套播客参数（#59）。写盘给 step2 / step3 复用
        from .quality import profile_from_srt, save_profile
        from backend.core.job_budget import adapt_clip_job_for_duration, touch_clip_job_progress
        profile = profile_from_srt(srt_data)
        adapt_clip_job_for_duration(profile.total_sec)
        save_profile(profile, self.metadata_dir)
        outline_prompt = self.outline_prompt + profile.prompt_hint()
        logger.info(f"时长画像: {profile.tier}，总时长 {profile.total_sec:.0f}s，建议话题数 {profile.topics_hint}")

        # 2. 基于时间智能分块（短 / 中视频整条一块，长视频 ~30 分钟一块）
        interval = 30 if profile.tier == "long" else max(1, int(profile.total_sec // 60) + 1)
        chunks = self.text_processor.chunk_srt_data(srt_data, interval_minutes=interval)
        # 本地/兼容接口把有效分块上限压到 2000；step2 读这里写盘的字幕块，不再切分。
        from .settings import effective_chunk_size
        chunk_chars = effective_chunk_size()
        chunks = self.text_processor.limit_srt_chunk_size(chunks, chunk_chars)
        logger.info(f"文本已按~{interval}分钟/块切分，单块上限 {chunk_chars} 字符，共{len(chunks)}个块")
        
        # 3. 保存文本块和SRT块到中间文件
        chunk_files = self._save_chunks_to_files(chunks)
        self._save_srt_chunks(chunks)
        
        all_outlines = []
        failed_chunks = 0
        last_error: Optional[BaseException] = None
        
        # 4. 每个文本块独立调用模型（并行，结果按块顺序）
        from backend.core.llm_degrade import chunk_call_budget
        from . import shard_cache

        call, cache_route = None, None
        if chunk_files:
            call, cache_route = shard_cache.pin_call_route(self.llm_client.call_with_retry)

        @chunk_call_budget()
        @chunk_failure_context("step1_outline")
        def outline_chunk(item):
            from backend.core.job_budget import JobDurationExceeded
            from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted, checkpoint
            from backend.core.result_retry import MAX_ATTEMPTS, classify_for_retry

            stop_errors = (JobStopped, ProjectDeleted, ServiceRestarted, JobDurationExceeded)
            i, chunk_file = item
            logger.info(f"处理第{i+1}/{len(chunks)}个文本块")
            try:
                with open(chunk_file, 'r', encoding='utf-8') as f:
                    chunk_text = f.read()
            except Exception as e:
                e = log_safe_exception(e)
                logger.error(f"处理第{i+1}个文本块失败: {sanitize_exception_text(e)}")
                return [], e

            def _outline_text(text: str, depth: int = 0):
                from backend.core import llm_usage
                from backend.core.llm_degrade import fail_fast_on_timeout, single_attempt_cap

                cache_generation = shard_cache.generation(self.metadata_dir)
                logical_key = shard_cache.make_key(
                    engine='legacy_step1',
                    engine_version=1,
                    source={'srt': srt_data},
                    prompt=outline_prompt,
                    payload={'text': text},
                    window={
                        'chunk_index': i,
                        'depth': depth,
                        'content_hash': shard_cache.digest(text),
                    },
                    route=cache_route,
                    generation=cache_generation,
                )

                def cached_validate(value):
                    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
                        raise ValueError('cached outline is invalid')
                    for item in value:
                        if (
                            set(item) != {'title', 'subtopics', 'chunk_index'}
                            or not isinstance(item['title'], str)
                            or not item['title'].strip()
                            or type(item['chunk_index']) is not int
                            or not isinstance(item['subtopics'], list)
                            or not all(isinstance(topic, str) for topic in item['subtopics'])
                        ):
                            raise ValueError('cached outline fields are invalid')
                    return value

                cached_outline = shard_cache.load(
                    self.metadata_dir,
                    logical_key,
                    validate=cached_validate,
                )
                if cached_outline is not None:
                    return cached_outline, None

                halves = _split_chunk_text(text) if depth < _MAX_SPLIT_DEPTH else None
                can_split = halves is not None
                local_error: Exception | None = None
                attempts_for_slice = 1 if depth > 0 else MAX_ATTEMPTS
                for attempt in range(attempts_for_slice):
                    checkpoint()
                    llm_usage.set_last_finish_reason(None)
                    try:
                        # Reserve shared CHUNK_CALL_CAP (6) budget:
                        # - depth == 0: fail fast on TIMEOUT only so halves can run while 429/5xx degrade normally.
                        # - depth > 0: cap each half to 1 attempt so a failing left half never starves the right half.
                        with fail_fast_on_timeout(can_split), single_attempt_cap(depth > 0):
                            response = call(outline_prompt, {"text": text})
                    except stop_errors:
                        raise
                    except Exception as raw_err:
                        splittable = can_split and is_splittable_chunk_error(raw_err)
                        e = log_safe_exception(raw_err)
                        local_error = e
                        if splittable and halves is not None:
                            logger.warning(
                                "第%d个文本块触发超时或超长（depth=%d，%d字），拆分为两半重试",
                                i + 1, depth + 1, len(text),
                            )
                            left_out, left_err = _outline_text(halves[0], depth + 1)
                            right_out, right_err = _outline_text(halves[1], depth + 1)
                            combined = left_out + right_out
                            if combined:
                                return combined, None
                            return [], (left_err or right_err or e)
                        _kind, retryable = classify_for_retry(e)
                        logger.error(f"处理第{i+1}个文本块失败: {sanitize_exception_text(e)}")
                        if not retryable:
                            return [], e
                        if attempt >= attempts_for_slice - 1:
                            return [], e
                        continue
                    if not response:
                        if can_split and halves is not None and llm_usage.last_finish_reason() in _TRUNCATED_FINISH_REASONS:
                            logger.warning(
                                "第%d个文本块返回空截断响应（depth=%d，%d字），拆分为两半重试",
                                i + 1, depth + 1, len(text),
                            )
                            left_out, left_err = _outline_text(halves[0], depth + 1)
                            right_out, right_err = _outline_text(halves[1], depth + 1)
                            combined = left_out + right_out
                            if combined:
                                return combined, None
                            return [], (left_err or right_err)
                        logger.warning(f"处理第{i+1}个文本块时返回空响应")
                        if attempt >= attempts_for_slice - 1:
                            return [], None
                        continue
                    parsed = self._parse_outline_response(response, i)
                    if parsed:
                        shard_cache.store(
                            self.metadata_dir,
                            logical_key,
                            parsed,
                            validate=cached_validate,
                        )
                        touch_clip_job_progress()
                        return parsed, None
                    if can_split and halves is not None and llm_usage.last_finish_reason() in _TRUNCATED_FINISH_REASONS:
                        logger.warning(
                            "第%d个文本块输出被截断（depth=%d，%d字），拆分为两半重试",
                            i + 1, depth + 1, len(text),
                        )
                        left_out, left_err = _outline_text(halves[0], depth + 1)
                        right_out, right_err = _outline_text(halves[1], depth + 1)
                        combined = left_out + right_out
                        if combined:
                            return combined, None
                        return [], (left_err or right_err)
                    if attempt >= attempts_for_slice - 1:
                        return [], None
                return [], local_error

            from backend.core.llm_degrade import chunk_call_budget
            with chunk_call_budget():
                return _outline_text(chunk_text, 0)

        from .concurrency import map_chunks
        for parsed_outlines, error in map_chunks(outline_chunk, enumerate(chunk_files)):
            # 单块失败可以继续（长视频某一块偶发超时不该毁掉整条），但要记账：
            # 全部失败 = 提供商 / key / 模型不对，必须报错而不是交一个空大纲出去
            if error is not None:
                failed_chunks += 1
                last_error = error
            all_outlines.extend(parsed_outlines)

        total_chunks = len(chunk_files)
        if total_chunks and failed_chunks == total_chunks:
            # Logs and user messages must both exclude the provider's raw text.
            logger.warning("大纲提取失败：%s/%s 个文本块调用模型都失败了。最后一次错误：%s: %s",
                           failed_chunks, total_chunks, type(last_error).__name__, sanitize_exception_text(last_error))
            detail = f"大纲提取失败：{failed_chunks}/{total_chunks} 个文本块调用模型都失败了。"
            from backend.core.llm_retry import studio_code_for
            from backend.core.upstream_errors import (
                UpstreamErrorType,
                classify_exception,
                http_error_parts,
            )
            info = classify_exception(last_error) if last_error is not None else None
            status = None
            kind = ""
            if info is not None and last_error is not None:
                status, _body = http_error_parts(last_error)
                kind = info.error_type.value
            if info is not None and info.error_type is not UpstreamErrorType.UNKNOWN:
                raise PipelineFailure(
                    "ANALYZE", MODEL_CALL_MESSAGES["llm_auth_invalid"] if info.error_type is UpstreamErrorType.INVALID_KEY else info.hint_key, "",
                    code=studio_code_for(info.error_type, status),
                    http_status=status or http_status_of(last_error),
                    upstream_error_type=kind,
                ) from last_error
            if looks_like_llm_setup_error(str(http_error_parts(last_error)[1])):
                raise llm_key_failure("ANALYZE", detail) from last_error
            code = studio_code_for(info.error_type, status) if info is not None else model_call_error_code(last_error)
            fixed = MODEL_CALL_MESSAGES.get(code)
            if fixed:
                raise PipelineFailure(
                    "ANALYZE", fixed, "", code=code,
                    http_status=status, upstream_error_type=kind,
                ) from last_error
            raise PipelineFailure(
                "ANALYZE", detail, HINT_CHECK_LLM, code=code,
                http_status=status, upstream_error_type=kind,
            ) from last_error
        if failed_chunks:
            logger.warning(f"{failed_chunks}/{total_chunks} 个文本块失败，用其余块继续。最后一次错误：{sanitize_exception_text(last_error)}")
        
        # 5. 合并和去重
        final_outlines = self._merge_outlines(all_outlines)
        if not final_outlines:
            raise PipelineFailure(
                "ANALYZE",
                f"模型返回的内容无法解析为大纲（{total_chunks} 个文本块均未得到有效话题）。",
                "换一个更强或更稳定的模型（如 qwen-plus / gpt-4o-mini）后重试；若用本地模型，确认它支持中文长文本。",
                code="invalid_response",
            )
        
        logger.info(f"大纲提取完成，共{len(final_outlines)}个话题")
        return final_outlines

    def _save_chunks_to_files(self, chunks: List[Dict]) -> List[Path]:
        """将文本块保存为单独的 .txt 文件"""
        chunk_files = []
        for chunk in chunks:
            chunk_index = chunk['chunk_index']
            text_content = chunk['text']
            file_path = self.chunks_dir / f"chunk_{chunk_index}.txt"
            
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(text_content)
            chunk_files.append(file_path)
        
        logger.info("所有文本块已保存")
        return chunk_files

    def _save_srt_chunks(self, chunks: List[Dict]):
        """将SRT数据块保存为单独的 .json 文件"""
        for chunk in chunks:
            chunk_index = chunk['chunk_index']
            srt_entries = chunk['srt_entries']
            file_path = self.srt_chunks_dir / f"chunk_{chunk_index}.json"
            
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(srt_entries, f, ensure_ascii=False, indent=2)
        
        (self.srt_chunks_dir / "manifest.json").write_text(
            json.dumps([f"chunk_{chunk['chunk_index']}.json" for chunk in chunks]), encoding="utf-8"
        )
        logger.info("所有SRT块已保存")

    def _parse_outline_response(self, response: str, chunk_index: int) -> List[Dict]:
        """
        解析大模型的大纲响应 (与之前版本保持一致，无质量检查)
        
        Args:
            response: 大模型响应
            chunk_index: 当前处理的块索引
            
        Returns:
            解析后的大纲结构
        """
        # 分类提示词同时存在 JSON 和 Markdown 契约，统一成下游结构。
        from ..utils.llm_client import strip_thinking_blocks
        response = strip_thinking_blocks(response)
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", response.strip(), flags=re.IGNORECASE)
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            data = None
        if isinstance(data, list):
            return [
                {"title": item["title"].strip(),
                 "subtopics": [s.strip() for s in item.get("subtopics", []) if isinstance(s, str) and s.strip()],
                 "chunk_index": chunk_index}
                for item in data
                if isinstance(item, dict) and isinstance(item.get("title"), str)
                and item["title"].strip() and isinstance(item.get("subtopics", []), list)
            ]
        outlines = []
        lines = response.split('\n')
        current_outline = None
        
        for line in lines:
            line = line.strip()
            
            if re.match(r'^\d+\.\s*\*\*', line):
                if current_outline:
                    outlines.append(current_outline)
                
                topic_name = line.split('**')[1] if '**' in line else line.split('.', 1)[1].strip()
                current_outline = {
                    'title': topic_name,
                    'subtopics': [],
                    'chunk_index': chunk_index
                }
            
            elif line.startswith('-') and current_outline:
                subtopic = line[1:].strip()
                if subtopic and len(subtopic) <= 200:
                    current_outline['subtopics'].append(subtopic)
        
        if current_outline:
            outlines.append(current_outline)
        
        return outlines
    
    def _merge_outlines(self, outlines: List[Dict]) -> List[Dict]:
        """
        合并和去重大纲，保留最先出现的版本
        """
        unique_outlines = {}
        for outline in outlines:
            title = outline['title']
            if title not in unique_outlines:
                unique_outlines[title] = outline
        return list(unique_outlines.values())
    
    def save_outline(self, outlines: List[Dict], output_path: Optional[Path] = None) -> Path:
        """
        保存大纲到文件
        """
        if output_path is None:
            output_path = self.metadata_dir / "step1_outline.json"
        
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(outlines, f, ensure_ascii=False, indent=2)
        
        logger.info("大纲已保存")
        return output_path
    

def run_step1_outline(srt_path: Path, metadata_dir: Path = None, output_path: Optional[Path] = None, prompt_files: Dict = None) -> List[Dict]:
    """
    运行Step 1: 大纲提取
    """
    if metadata_dir is None:
        metadata_dir = METADATA_DIR
        
    extractor = OutlineExtractor(metadata_dir, prompt_files)
    outlines = extractor.extract_outline(srt_path)
    
    if output_path is None:
        output_path = metadata_dir / "step1_outline.json"
        
    extractor.save_outline(outlines, output_path)
    
    return outlines
