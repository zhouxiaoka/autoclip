"""
Step 4: 标题生成 - 为高质量内容生成吸引人的标题
"""
import json
import re
from typing import List, Dict, Any, Optional
from pathlib import Path
from collections import defaultdict

# 导入依赖
from ..utils.llm_client import LLMClient
from ..utils.text_processor import TextProcessor
from ..core.shared_config import PROMPT_FILES, METADATA_DIR
from backend.core.failure_logging import failure_logger, chunk_failure_context

logger = failure_logger(__name__)

class TitleGenerator:
    """标题生成器"""
    
    def __init__(self, metadata_dir: Optional[Path] = None, prompt_files: Dict = None):
        self.llm_client = LLMClient()
        self.text_processor = TextProcessor()
        
        # 加载提示词
        prompt_files_to_use = prompt_files if prompt_files is not None else PROMPT_FILES
        with open(prompt_files_to_use['title'], 'r', encoding='utf-8') as f:
            self.title_prompt = f.read()
        
        # 使用传入的metadata_dir或默认值
        if metadata_dir is None:
            metadata_dir = METADATA_DIR
        self.metadata_dir = metadata_dir
        self.llm_raw_output_dir = self.metadata_dir / "step4_llm_raw_output"
    
    def generate_titles(self, high_score_clips: List[Dict]) -> List[Dict]:
        """
        为高分切片生成标题 (新版：按块批量处理，并增加缓存)
        """
        if not high_score_clips:
            return []
            
        logger.info(f"开始为 {len(high_score_clips)} 个高分片段进行批量标题生成...")
        
        self.llm_raw_output_dir.mkdir(parents=True, exist_ok=True)
        from . import shard_cache

        call, cache_route = shard_cache.pin_call_route(self.llm_client.call_with_retry)
        metadata_dir = self.metadata_dir
        source_key = [
            {
                'id': clip.get('id'),
                'chunk_index': clip.get('chunk_index', 0),
                'outline': clip.get('outline'),
                'content': clip.get('content'),
                'recommend_reason': clip.get('recommend_reason'),
            }
            for clip in high_score_clips
        ]
        
        clips_by_chunk = defaultdict(list)
        for clip in high_score_clips:
            clips_by_chunk[clip.get('chunk_index', 0)].append(clip)
            
        all_clips_with_titles = []

        @chunk_failure_context("step4_title")
        def title_chunk(item):
            chunk_index, chunk_clips = item
            logger.info(f"处理块 {chunk_index}，其中包含 {len(chunk_clips)} 个片段...")
            
            try:
                logger.info(f"  > 开始调用API生成标题...")
                input_for_llm = [
                    {
                        "id": clip.get('id'),
                        "title": clip.get('outline'),  # 使用outline字段作为title
                        "content": clip.get('content'),
                        "recommend_reason": clip.get('recommend_reason')
                    } for clip in chunk_clips
                ]
                cache_generation = (
                    shard_cache.generation(metadata_dir)
                    if metadata_dir is not None
                    else None
                )
                logical_key = None
                if metadata_dir is not None:
                    logical_key = shard_cache.make_key(
                        engine='legacy_step4',
                        engine_version=1,
                        source=[item for item in source_key if item['chunk_index'] == chunk_index],
                        prompt=self.title_prompt,
                        payload=input_for_llm,
                        window={
                            'chunk_index': chunk_index,
                            'content_hash': shard_cache.digest(input_for_llm),
                        },
                        route=cache_route,
                        generation=cache_generation,
                    )

                expected_ids = [
                    str(clip.get('id'))
                    for clip in chunk_clips
                    if clip.get('id') is not None
                ]

                def cached_validate(value):
                    if not isinstance(value, dict):
                        raise ValueError('cached title map is invalid')
                    if any(
                        not isinstance(value.get(clip_id), str)
                        or not value[clip_id].strip()
                        for clip_id in expected_ids
                    ):
                        raise ValueError('cached title map is incomplete')
                    return value

                cached_titles = (
                    shard_cache.load(metadata_dir, logical_key, validate=cached_validate)
                    if logical_key is not None
                    else None
                )
                raw_response = ''
                if cached_titles is not None:
                    titles_map = cached_titles
                else:
                    raw_response = call(self.title_prompt, input_for_llm)
                
                if raw_response:
                    # 调试文件不作缓存，仅保留响应长度。
                    llm_cache_path = self.llm_raw_output_dir / f"chunk_{chunk_index}.txt"
                    with open(llm_cache_path, 'w', encoding='utf-8') as f:
                        f.write(f"response_length={len(raw_response)}\n")
                    logger.info("  > LLM响应 length=%s", len(raw_response))
                    titles_map = self.llm_client.parse_json_response(raw_response)
                    if isinstance(titles_map, dict) and logical_key is not None:
                        shard_cache.store(
                            metadata_dir,
                            logical_key,
                            titles_map,
                            validate=cached_validate,
                        )
                elif cached_titles is None:
                    titles_map = {}
                
                if not isinstance(titles_map, dict):
                    logger.warning("  > LLM返回的标题不是一个字典，跳过该块 response_length=%s", len(raw_response or ""))
                    # 即使失败，也把原始片段加回去，避免数据丢失
                    return chunk_clips

                for clip in chunk_clips:
                    clip_id = clip.get('id')
                    generated_title = titles_map.get(clip_id)
                    if generated_title and isinstance(generated_title, str):
                        clip['generated_title'] = generated_title
                        # 日志仅保留标题长度。
                        outline = clip.get('outline', {})
                        if isinstance(outline, dict):
                            title = outline.get('title', '未知标题')
                        else:
                            title = str(outline)
                        logger.info("  > 生成标题 outline_length=%s title_length=%s", len(title), len(generated_title))
                    else:
                        clip['generated_title'] = clip.get('outline', f"片段_{clip_id}")  # 使用outline作为fallback
                        logger.warning("  > 未能找到或解析标题，使用原始outline")
                
                return chunk_clips

            except Exception as e:
                logger.error("生成标题失败: %s message_length=%s", type(e).__name__, len(str(e)))
                # 即使出错，也添加原始数据以防丢失
                return chunk_clips

        from .concurrency import map_chunks
        for chunk_clips in map_chunks(title_chunk, clips_by_chunk.items()):
            all_clips_with_titles.extend(chunk_clips)
        logger.info("所有高分片段标题生成完成")
        return all_clips_with_titles
        
    def save_clips_with_titles(self, clips_with_titles: List[Dict], output_path: Path):
        """保存带标题的片段数据"""
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(clips_with_titles, f, ensure_ascii=False, indent=2)
        logger.info("带标题的片段数据已保存 count=%s", len(clips_with_titles))

def run_step4_title(high_score_clips_path: Path, output_path: Optional[Path] = None, metadata_dir: Optional[str] = None, prompt_files: Dict = None) -> List[Dict]:
    """
    运行Step 4: 标题生成
    
    Args:
        high_score_clips_path: 高分切片文件路径
        output_path: 输出文件路径，默认为step4_titles.json
        metadata_dir: 元数据目录路径
        prompt_files: 自定义提示词文件
        
    Returns:
        带标题的切片列表
        
    Note:
        此步骤只保存step4_titles.json文件，包含带标题的片段数据。
        clips_metadata.json文件将在step6中统一保存，避免重复保存。
    """
    # 加载高分片段
    with open(high_score_clips_path, 'r', encoding='utf-8') as f:
        high_score_clips = json.load(f)
        
    # 创建标题生成器
    if metadata_dir is None:
        metadata_dir = METADATA_DIR
    title_generator = TitleGenerator(metadata_dir=Path(metadata_dir), prompt_files=prompt_files)
    
    # 生成标题
    clips_with_titles = title_generator.generate_titles(high_score_clips)
    
    # 确定输出路径
    if metadata_dir is None:
        metadata_dir = METADATA_DIR
    
    if output_path is None:
        output_path = Path(metadata_dir) / "step4_titles.json"
        
    # 保存带标题的片段数据到step4_titles.json
    title_generator.save_clips_with_titles(clips_with_titles, output_path)
    
    # 重要说明：clips_metadata.json将在step6中保存，这里不重复保存
    # 这样可以避免数据重复和保存逻辑混乱
    
    return clips_with_titles
