"""
Step 3: 内容评分 - 对每个话题进行质量评分，筛选出高质量内容
"""
from contextlib import contextmanager
import contextvars
import json
import math
import re
from typing import List, Dict, Any, Optional
from pathlib import Path
from collections import defaultdict
from .scoring_backend import ScoringBackend, LLMScoringBackend

# 导入依赖
from ..utils.llm_client import LLMClient
from ..utils.text_processor import TextProcessor
from ..core.shared_config import PROMPT_FILES, METADATA_DIR, MIN_SCORE_THRESHOLD
from backend.core.failure_logging import failure_logger, chunk_failure_context

logger = failure_logger(__name__)

# CLI `--min-score` 之类的显式覆盖：优先级最高。None = 用设置页保存的值，再退到 MIN_SCORE_THRESHOLD
MIN_SCORE_OVERRIDE: Optional[float] = None
_MIN_SCORE_CTX: contextvars.ContextVar[Optional[float]] = contextvars.ContextVar(
    'autoclip_min_score_override', default=None
)


@contextmanager
def relaxed_min_score(threshold: float = 0.45):
    """Thread-local bounded min-score relaxation for 1x timeline_empty recovery."""
    token = _MIN_SCORE_CTX.set(float(threshold))
    try:
        yield
    finally:
        _MIN_SCORE_CTX.reset(token)


def resolve_min_score_threshold() -> float:
    """显式覆盖 > 线程局部放宽覆盖 > 设置页「最低评分阈值」（settings.json，热重载）> 代码默认 0.7。
    设置页那个值以前只改了 API 进程的内存，流水线从来没读过。"""
    if MIN_SCORE_OVERRIDE is not None:
        return float(MIN_SCORE_OVERRIDE)
    ctx_override = _MIN_SCORE_CTX.get()
    base = float(MIN_SCORE_THRESHOLD)
    try:
        from ..core.llm_manager import get_llm_manager
        value = get_llm_manager().get_processing_setting("min_score_threshold")
        if value is not None:
            value = float(value)
            if 0.0 < value <= 1.0:
                base = value
            else:
                logger.warning(f"设置页的最低评分阈值 {value} 不在 (0, 1]，使用默认 {MIN_SCORE_THRESHOLD}")
    except Exception as e:  # noqa: BLE001
        logger.debug("读取设置页评分阈值失败，使用默认值: %s message_length=%s", type(e).__name__, len(str(e)))
    if ctx_override is not None and 0.0 < ctx_override <= 1.0:
        return min(base, float(ctx_override))
    return base

class ClipScorer:
    """内容评分器"""
    
    def __init__(self, prompt_files: Dict = None, metadata_dir: Path = None,
                 scoring_backend: Optional[ScoringBackend] = None):
        self.text_processor = TextProcessor()
        self.metadata_dir = Path(metadata_dir) if metadata_dir else None
        
        # 加载提示词
        prompt_files_to_use = prompt_files if prompt_files is not None else PROMPT_FILES
        with open(prompt_files_to_use['recommendation'], 'r', encoding='utf-8') as f:
            self.recommendation_prompt = f.read()

        self.scoring_backend = scoring_backend if scoring_backend is not None else LLMScoringBackend(LLMClient(), self.recommendation_prompt)

        from .quality import load_srt_chunks
        self._srt_entries = load_srt_chunks(self.metadata_dir) if self.metadata_dir else []
    
    def score_clips(self, timeline_data: List[Dict]) -> List[Dict]:
        """
        为切片评分 (新版：按块批量处理，并使用LLM进行综合评估)
        """
        if not timeline_data:
            logger.warning("时间线数据为空，无法评分")
            return []
            
        logger.info(f"开始为 {len(timeline_data)} 个切片进行批量评分...")
        
        # 1. 按 chunk_index 对所有 timeline 数据进行分组
        timeline_by_chunk = defaultdict(list)
        for item in timeline_data:
            chunk_index = item.get('chunk_index')
            if chunk_index is not None:
                timeline_by_chunk[chunk_index].append(item)
            else:
                logger.warning("  > 话题缺少 chunk_index，将被跳过 outline_length=%s", len(str(item.get('outline', ''))))
        
        all_scored_clips = []
        from . import shard_cache

        metadata_dir = getattr(self, 'metadata_dir', None)
        scoring_backend = getattr(self, 'scoring_backend', None)
        builtin_backend = type(scoring_backend) is LLMScoringBackend
        cache_prompt = (
            scoring_backend.prompt
            if builtin_backend
            else getattr(self, 'recommendation_prompt', '')
        )
        score_call = None
        backend_client = getattr(scoring_backend, 'client', None)
        backend_call = getattr(backend_client, 'call_with_retry', None)
        if builtin_backend and callable(backend_call):
            score_call, cache_route = shard_cache.pin_call_route(backend_call)
        else:
            cache_route = shard_cache.route_identity()
        backend_identity = getattr(scoring_backend, 'shard_cache_identity', None)
        cache_enabled = metadata_dir is not None and (
            type(scoring_backend) is LLMScoringBackend
            or callable(backend_identity)
        )
        backend_key = None
        if cache_enabled and callable(backend_identity):
            try:
                backend_key = backend_identity()
            except Exception as error:  # noqa: BLE001 - unstable identity disables only shard caching
                logger.warning(
                    "评分后端缓存身份不可用，跳过分片缓存: %s",
                    type(error).__name__,
                )
                cache_enabled = False
        # 2. 每个块独立评分（并行，结果按块顺序）
        @chunk_failure_context("step3_scoring")
        def score_chunk(item):
            chunk_index, chunk_items = item
            logger.info(f"处理块 {chunk_index}，其中包含 {len(chunk_items)} 个话题...")
            try:
                cache_generation = (
                    shard_cache.generation(metadata_dir)
                    if metadata_dir is not None
                    else None
                )
                logical_key = None
                if cache_enabled:
                    logical_key = shard_cache.make_key(
                        engine='legacy_step3',
                        engine_version=1,
                        source={
                            'timeline': timeline_data,
                            'srt': self._srt_entries,
                            'backend': backend_key,
                        },
                        prompt=cache_prompt,
                        payload=chunk_items,
                        window={
                            'chunk_index': chunk_index,
                            'content_hash': shard_cache.digest(chunk_items),
                        },
                        route=cache_route,
                        generation=cache_generation,
                    )

                def cached_validate(value):
                    if (
                        not isinstance(value, list)
                        or len(value) != len(chunk_items)
                        or not all(isinstance(row, dict) for row in value)
                    ):
                        raise ValueError('cached scoring batch is invalid')
                    expected = {
                        str(clip.get('id')): clip
                        for clip in chunk_items
                        if clip.get('id') is not None
                    }
                    if len(expected) != len(chunk_items):
                        raise ValueError('cached scoring clip identity is missing')
                    seen = set()
                    for row in value:
                        clip_id = str(row.get('id'))
                        original = expected.get(clip_id)
                        score = row.get('final_score')
                        if (
                            original is None
                            or clip_id in seen
                            or row.get('outline') != original.get('outline')
                            or row.get('start_time') != original.get('start_time')
                            or row.get('end_time') != original.get('end_time')
                            or isinstance(score, bool)
                            or not isinstance(score, (int, float))
                            or not math.isfinite(float(score))
                            or not 0.0 <= float(score) <= 1.0
                            or not isinstance(row.get('recommend_reason'), str)
                            or row.get('score_source') not in {'llm', 'backend'}
                        ):
                            raise ValueError('cached scoring fields are invalid')
                        seen.add(clip_id)
                    if seen != set(expected):
                        raise ValueError('cached scoring batch is incomplete')
                    return value

                cached = (
                    shard_cache.load(metadata_dir, logical_key, validate=cached_validate)
                    if logical_key is not None
                    else None
                )
                if cached is not None:
                    return cached
                scored_chunk_items = self._get_llm_evaluation(chunk_items, call=score_call)
                if not scored_chunk_items:
                    logger.warning(f"块 {chunk_index} 的LLM评估返回为空，跳过。")
                if scored_chunk_items and logical_key is not None and not any(
                    row.get('score_source') == 'fallback' for row in scored_chunk_items
                ):
                    shard_cache.store(
                        metadata_dir,
                        logical_key,
                        scored_chunk_items,
                        validate=cached_validate,
                    )
                return scored_chunk_items or []
            except Exception as e:
                logger.error("评分块处理失败: %s message_length=%s", type(e).__name__, len(str(e)))
                return []

        from .concurrency import map_chunks
        for scored_chunk_items in map_chunks(score_chunk, timeline_by_chunk.items()):
            all_scored_clips.extend(scored_chunk_items)

        # 4. 按最终得分对所有结果进行排序
        if all_scored_clips:
            all_scored_clips.sort(key=lambda x: x.get('final_score', 0), reverse=True)
            # 保持Step 2分配的固定ID，不再重新分配
            logger.info("按评分排序完成，保持原有固定ID不变")
            
            # 最终按ID排序，确保时间顺序的一致性
            all_scored_clips.sort(key=lambda x: int(x.get('id', 0)))
            logger.info("按ID排序完成，保持时间顺序")
                
        logger.info("所有切片评分完成")
        return all_scored_clips
    
    def _excerpt(self, clip: Dict) -> str:
        if not self._srt_entries:
            return ""
        from .quality import excerpt_between, to_seconds
        try:
            return excerpt_between(self._srt_entries, to_seconds(clip["start_time"]), to_seconds(clip["end_time"]))
        except (KeyError, ValueError, TypeError):
            return ""

    def _get_llm_evaluation(self, clips: List[Dict], *, call=None) -> List[Dict]:
        """
        使用LLM进行批量评估，为每个clip添加 final_score 和 recommend_reason。
        数量对不上时按 outline 对齐，不再整块丢弃（#11）。
        """
        from .quality import align_scores

        try:
            input_for_llm = [
                {
                    "id": clip.get('id'),
                    "outline": clip.get('outline'),
                    "content": clip.get('content'),
                    "start_time": clip.get('start_time'),
                    "end_time": clip.get('end_time'),
                    "transcript": self._excerpt(clip),
                } for clip in clips
            ]

            if type(self.scoring_backend) is LLMScoringBackend and call is not None:
                raw = call(self.scoring_backend.prompt, input_for_llm)
                parsed_list = self.scoring_backend.client.parse_json_response(raw)
            else:
                parsed_list = self.scoring_backend.score(input_for_llm)
            source = "llm" if isinstance(self.scoring_backend, LLMScoringBackend) else "backend"
            scored, stats = align_scores(clips, parsed_list, score_source=source)
            logger.info(f"  > 评分对齐: 命中 {stats['matched']}，兜底 {stats['fallback']}")
            return scored

        except Exception as e:
            logger.error("LLM批量评估失败: %s message_length=%s", type(e).__name__, len(str(e)))
            scored, _ = align_scores(clips, [])
            return scored

    def save_scores(self, scored_clips: List[Dict], output_path: Path):
        """保存评分结果"""
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(scored_clips, f, ensure_ascii=False, indent=2)
        logger.info("评分结果已保存 count=%s", len(scored_clips))

def run_step3_scoring(timeline_path: Path, metadata_dir: Path = None, output_path: Optional[Path] = None, prompt_files: Dict = None,
                      scoring_backend: Optional[ScoringBackend] = None) -> List[Dict]:
    """
    运行Step 3: 内容评分与筛选
    
    Args:
        timeline_path: 时间线文件路径
        output_path: 输出文件路径
        prompt_files: 自定义提示词文件
        
    Returns:
        高分切片列表
    """
    # 加载时间线数据
    with open(timeline_path, 'r', encoding='utf-8') as f:
        timeline_data = json.load(f)
    
    if metadata_dir is None:
        metadata_dir = METADATA_DIR

    from .quality import load_profile, select_clips, save_report

    scorer = ClipScorer(prompt_files, metadata_dir=metadata_dir, scoring_backend=scoring_backend)
    scored_clips = scorer.score_clips(timeline_data)

    profile = load_profile(metadata_dir)
    threshold = resolve_min_score_threshold()
    high_score_clips, select_info = select_clips(scored_clips, threshold, profile)
    select_info["threshold"] = threshold
    save_report({"step3": select_info}, metadata_dir)
    logger.info(
        f"评分筛选: 候选 {select_info['candidates']} → 保留 {select_info['selected']}"
        f"（阈值 {threshold}，兜底补齐 {select_info['fallback_selected']}）"
    )

    all_scored_path = metadata_dir / "step3_all_scored.json"
    scorer.save_scores(scored_clips, all_scored_path)

    if output_path is None:
        output_path = metadata_dir / "step3_high_score_clips.json"
    scorer.save_scores(high_score_clips, output_path)

    return high_score_clips
