"""
大模型客户端 - 兼容性包装器，使用新的LLM管理器
"""
from backend.core.failure_attribution import ModelResponseInvalid  
import json
import os
import re
from typing import Dict, Any, List
from collections.abc import Generator

# 修复导入问题
try:
    from ..core.shared_config import MODEL_NAME
except ImportError:
    # 如果相对导入失败，尝试绝对导入
    import sys
    from pathlib import Path
    backend_path = Path(__file__).parent.parent
    if str(backend_path) not in sys.path:
        sys.path.insert(0, str(backend_path))
    from core.shared_config import MODEL_NAME

# 导入新的LLM管理器
try:
    from ..core.llm_manager import get_llm_manager
except ImportError:
    # 如果相对导入失败，尝试绝对导入
    import sys
    from pathlib import Path
    backend_path = Path(__file__).parent.parent
    if str(backend_path) not in sys.path:
        sys.path.insert(0, str(backend_path))
    from core.llm_manager import get_llm_manager

from backend.core.llm_telemetry import sanitize_exception_text, log_safe_exception
from backend.core.failure_logging import failure_logger
from backend.core.job_budget import JobDurationExceeded
from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted

logger = failure_logger(__name__)

_THINK_BLOCK_RE = re.compile(
    r'<(?:think|thought|thinking)\b[^>]*>[\s\S]*?</(?:think|thought|thinking)>',
    re.IGNORECASE,
)
_OPEN_THINK_TAG_RE = re.compile(r'<(?:think|thought|thinking)\b[^>]*>', re.IGNORECASE)
_FENCED_JSON_RE = re.compile(r'```(?:json)?\s*([\s\S]*?)\s*```', re.IGNORECASE)


def strip_thinking_blocks(text: str) -> str:
    """Strip <think>/<thought>/<thinking> reasoning blocks emitted by local & hybrid models."""
    cleaned = _THINK_BLOCK_RE.sub('', str(text or '')).strip()
    if cleaned and _OPEN_THINK_TAG_RE.search(cleaned):
        # Some local models emit an unclosed <think> before a fenced block or JSON payload.
        cleaned = _OPEN_THINK_TAG_RE.sub('', cleaned).strip()
    return cleaned

class LLMClient:
    """LLM客户端 - 兼容性包装器"""
    
    def __init__(self):
        self.model = MODEL_NAME
        self.llm_manager = get_llm_manager()
    
    def call(self, prompt: str, input_data: Any = None) -> str:
        """
        调用大模型API - 使用新的LLM管理器
        
        Args:
            prompt: 提示词
            input_data: 输入数据
            
        Returns:
            模型响应文本
        """
        try:
            return self.llm_manager.call(prompt, input_data)
        except (JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted):
            raise
        except Exception as e:
            logger.error("LLM调用失败: %s", sanitize_exception_text(e))
            raise log_safe_exception(e) from None
    
    def call_with_retry(self, prompt: str, input_data: Any = None, max_retries: int = 3, **kwargs) -> str:
        """
        带重试机制的API调用
        
        Args:
            prompt: 提示词
            input_data: 输入数据
            max_retries: 最大重试次数
            
        Returns:
            模型响应文本
        """
        try:
            return self.llm_manager.call_with_retry(prompt, input_data, max_retries, **kwargs)
        except (JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted, ModelResponseInvalid):
            raise
        except Exception as e:
            logger.error("LLM重试调用失败: %s", sanitize_exception_text(e))
            raise log_safe_exception(e) from None
    
    def _preprocess_llm_response(self, response: str) -> str:
        """
        预处理LLM响应，移除常见的非JSON内容
        """
        # 移除开头的标题和说明文字
        lines = response.split('\n')
        json_start = -1
        
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith('[') or stripped.startswith('{'):
                json_start = i
                break
        
        if json_start >= 0:
            response = '\n'.join(lines[json_start:])
        
        # 移除末尾的非JSON内容
        if '```' in response:
            # 如果有多个```，取第一个之前的内容
            parts = response.split('```')
            if len(parts) > 1:
                response = parts[0]
        
        return response.strip()
    
    def _auto_fix_response(self, response: str) -> str:
        """
        自动修复常见的响应问题
        """
        # 移除BOM和特殊字符
        response = response.lstrip('\ufeff')
        response = response.strip()
        
        # 修复中文引号
        response = response.replace('"', '\"').replace('"', '\"')
        
        return response
    
    def _validate_json_structure(self, parsed_data: Any) -> bool:
        """
        验证JSON结构的有效性
        """
        try:
            if not isinstance(parsed_data, list):
                logger.error(f"响应不是数组格式，实际类型: {type(parsed_data)}")
                return False
            
            for i, item in enumerate(parsed_data):
                if not isinstance(item, dict):
                    logger.error(f"第{i}个元素不是对象格式，实际类型: {type(item)}")
                    return False
                    
                # 检查基本字段（可根据具体需求调整）
                if 'outline' in item or 'start_time' in item or 'end_time' in item:
                    required_fields = ['outline', 'start_time', 'end_time']
                    for field in required_fields:
                        if field not in item:
                            logger.error(f"第{i}个元素缺少必需字段: {field}")
                            return False
        except Exception as e:
            logger.error("验证JSON结构时出错: %s", sanitize_exception_text(e))
            return False
        
        return True
    
    def parse_json_response(self, response: str) -> Any:
        """
        从可能包含Markdown格式的文本中解析JSON对象。
        该函数具有多层容错机制：
        1. 预处理响应，移除非JSON内容
        2. 优先从Markdown代码块提取。
        3. 如果失败，则尝试直接解析整个响应（在净化后）。
        4. 如果再次失败，则使用通用正则表达式寻找并解析JSON。
        5. 最后尝试修复常见JSON错误后再解析。
        """
        
        def sanitize_string(s: str) -> str:
            """增强的净化函数，移除可能导致JSON解析失败的字符"""
            # 移除BOM标记
            s = s.lstrip('\ufeff')
            # 移除前后空白符
            s = s.strip()
            # 移除可能的控制字符（保留必要的换行和制表符）
            s = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', s)
            return s
        
        def fix_common_json_errors(json_str: str) -> str:
            """修复常见的JSON格式错误"""
            # 记录原始字符串用于调试
            original_str = json_str
            
            # 1. 修复缺少逗号的问题
            json_str = re.sub(r'}\s*{', '},{', json_str)
            json_str = re.sub(r']\s*\[', '],[', json_str)
            
            # 2. 修复对象之间缺少逗号的问题（更精确的模式）
            json_str = re.sub(r'}\s*\n\s*{', '},\n{', json_str)
            
            # 3. 修复多余的逗号
            json_str = re.sub(r',\s*}', '}', json_str)
            json_str = re.sub(r',\s*]', ']', json_str)
            
            # 4. 修复单引号为双引号
            json_str = re.sub(r"'([^']*?)'\s*:", r'"\1":', json_str)
            json_str = re.sub(r":\s*'([^']*?)'", r': "\1"', json_str)
            
            # 5. 修复字段名没有引号的问题（只匹配对象起始/逗号后未加引号的键名，避免破坏已有引号键或字符串值内的冒号）
            json_str = re.sub(r'([{,]\s*)([a-zA-Z_][a-zA-Z0-9_]*)\s*:', r'\1"\2":', json_str)
            
            # 6. 修复可能的换行符问题
            json_str = re.sub(r'\n\s*\n', '\n', json_str)
            
            # 7. 确保数组和对象的正确闭合
            # 统计括号和方括号的数量
            open_braces = json_str.count('{')
            close_braces = json_str.count('}')
            open_brackets = json_str.count('[')
            close_brackets = json_str.count(']')
            
            # 如果括号不匹配，尝试修复
            if open_braces > close_braces:
                json_str += '}' * (open_braces - close_braces)
            if open_brackets > close_brackets:
                json_str += ']' * (open_brackets - close_brackets)
            
            # 记录修复过程
            if json_str != original_str:
                logger.debug("JSON修复前 length=%s", len(original_str))
                logger.debug("JSON修复后 length=%s", len(json_str))
            
            return json_str

        response = strip_thinking_blocks(response)

        # 1. 优先尝试从 Markdown 代码块中提取（必须在 _preprocess_llm_response 截断 ``` 之前）
        for match in _FENCED_JSON_RE.finditer(response):
            json_str = sanitize_string(match.group(1))
            if not json_str:
                continue
            try:
                return json.loads(json_str)
            except json.JSONDecodeError as e:
                logger.warning("从Markdown提取的内容解析失败 (%s length=%s)，将尝试修复后解析。", sanitize_exception_text(e), len(json_str))
                try:
                    fixed_json = fix_common_json_errors(json_str)
                    return json.loads(fixed_json)
                except json.JSONDecodeError:
                    continue

        # 2. 尝试直接解析整个响应
        try:
            sanitized_response = sanitize_string(response)
            if sanitized_response:
                return json.loads(sanitized_response)
        except json.JSONDecodeError:
            pass

        # 3. 精确扫描首个合法 JSON 数组/对象（避免正文里带 [1] 或 {note} 被贪婪正则截坏）
        sanitized_full = sanitize_string(response)
        decoder = json.JSONDecoder()
        scan_index = 0
        while scan_index < len(sanitized_full):
            if sanitized_full[scan_index] in '{[':
                try:
                    parsed_obj, _ = decoder.raw_decode(sanitized_full, scan_index)
                    if isinstance(parsed_obj, (dict, list)):
                        return parsed_obj
                except json.JSONDecodeError:
                    pass
            scan_index += 1

        # 4. 预处理响应，移除非JSON内容后再尝试
        preprocessed = self._preprocess_llm_response(response)
        logger.debug("预处理后的响应 length=%s", len(preprocessed))
        try:
            sanitized_response = sanitize_string(preprocessed)
            if sanitized_response:
                return json.loads(sanitized_response)
        except json.JSONDecodeError:
            # 5. 最后一次尝试：用通用正则寻找并修复常见 JSON 错误
            logger.warning("直接解析响应失败，尝试使用通用正则寻找JSON...")
            matched_candidate = False
            for candidate in (preprocessed, response):
                json_match = re.search(r'\[[\s\S]*\]|\{[\s\S]*\}', candidate, re.DOTALL)
                if not json_match:
                    continue
                matched_candidate = True
                json_str = sanitize_string(json_match.group())
                try:
                    return json.loads(json_str)
                except json.JSONDecodeError:
                    try:
                        fixed_json = fix_common_json_errors(json_str)
                        return json.loads(fixed_json)
                    except json.JSONDecodeError as final_e:
                        logger.error("最终尝试解析失败: %s length=%s", sanitize_exception_text(final_e), len(response))
            if matched_candidate:
                # the model answered (200) with content that is not JSON: a model failure.
                raise ModelResponseInvalid(f"无法从响应中解析出有效的JSON length={len(response)}") from None

            # 如果连通用正则都找不到，就彻底失败
            raise ModelResponseInvalid(f"无法从响应中解析出有效的JSON length={len(response)}") from None
    
    def get_current_provider_info(self) -> Dict[str, Any]:
        """获取当前提供商信息"""
        return self.llm_manager.get_current_provider_info()
