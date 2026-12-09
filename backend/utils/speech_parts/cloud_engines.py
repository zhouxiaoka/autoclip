"""Cloud & custom HTTP ASR engine implementations (OpenAI/Azure/Google/Aliyun/Custom)."""
import base64
import logging
from pathlib import Path
from typing import Callable, Dict

import requests

from backend.utils.speech_parts.types_and_audio import (
    LanguageCode,
    SpeechRecognitionConfig,
    SpeechRecognitionError,
    SpeechRecognitionMethod,
)

logger = logging.getLogger("backend.utils.speech_recognizer")


def generate_subtitle_openai_api(
    available_methods: Dict[SpeechRecognitionMethod, bool],
    video_path: Path,
    output_path: Path,
    config: SpeechRecognitionConfig,
) -> Path:
    """使用OpenAI API生成字幕"""
    if not available_methods[SpeechRecognitionMethod.OPENAI_API]:
        raise SpeechRecognitionError("OpenAI API不可用，请设置OPENAI_API_KEY环境变量")
    try:
        logger.info(f"开始使用OpenAI API生成字幕: {video_path}")
        raise SpeechRecognitionError("OpenAI API功能暂未实现，请使用本地Whisper")
    except Exception as e:
        error_msg = f"OpenAI API生成字幕时发生错误: {e}"
        logger.error(error_msg)
        raise SpeechRecognitionError(error_msg)


def generate_subtitle_azure_speech(
    available_methods: Dict[SpeechRecognitionMethod, bool],
    video_path: Path,
    output_path: Path,
    config: SpeechRecognitionConfig,
) -> Path:
    """使用Azure Speech Services生成字幕"""
    if not available_methods[SpeechRecognitionMethod.AZURE_SPEECH]:
        raise SpeechRecognitionError("Azure Speech Services不可用，请设置AZURE_SPEECH_KEY和AZURE_SPEECH_REGION环境变量")
    try:
        logger.info(f"开始使用Azure Speech Services生成字幕: {video_path}")
        raise SpeechRecognitionError("Azure Speech Services功能暂未实现，请使用本地Whisper")
    except Exception as e:
        error_msg = f"Azure Speech Services生成字幕时发生错误: {e}"
        logger.error(error_msg)
        raise SpeechRecognitionError(error_msg)


def generate_subtitle_google_speech(
    available_methods: Dict[SpeechRecognitionMethod, bool],
    video_path: Path,
    output_path: Path,
    config: SpeechRecognitionConfig,
) -> Path:
    """使用Google Speech-to-Text生成字幕"""
    if not available_methods[SpeechRecognitionMethod.GOOGLE_SPEECH]:
        raise SpeechRecognitionError("Google Speech-to-Text不可用，请设置GOOGLE_APPLICATION_CREDENTIALS或GOOGLE_SPEECH_API_KEY环境变量")
    try:
        logger.info(f"开始使用Google Speech-to-Text生成字幕: {video_path}")
        raise SpeechRecognitionError("Google Speech-to-Text功能暂未实现，请使用本地Whisper")
    except Exception as e:
        error_msg = f"Google Speech-to-Text生成字幕时发生错误: {e}"
        logger.error(error_msg)
        raise SpeechRecognitionError(error_msg)


def generate_subtitle_aliyun_speech(
    available_methods: Dict[SpeechRecognitionMethod, bool],
    extract_audio: Callable[[Path, Path], Path],
    video_path: Path,
    output_path: Path,
    config: SpeechRecognitionConfig,
) -> Path:
    """使用阿里云语音识别生成字幕"""
    if not available_methods[SpeechRecognitionMethod.ALIYUN_SPEECH]:
        raise SpeechRecognitionError("阿里云语音识别不可用，请配置API Key")
    try:
        logger.info(f"开始使用阿里云语音识别生成字幕: {video_path}")
        if not video_path.exists():
            raise SpeechRecognitionError(f"视频文件不存在: {video_path}")
        audio_path = extract_audio(video_path, output_path.parent)
        with open(audio_path, "rb") as audio_file:
            audio_data = base64.b64encode(audio_file.read()).decode("utf-8")
        request_data = {
            "model": "qwen3-asr-flash",
            "input": {"audio": f"data:audio/wav;base64,{audio_data}"},
            "parameters": {
                "format": "srt",
                "enable_timestamps": config.enable_timestamps,
                "enable_punctuation": config.enable_punctuation,
            },
        }
        headers = {
            "Authorization": f"Bearer {config.aliyun_access_key}",
            "Content-Type": "application/json",
        }
        response = requests.post(
            "https://dashscope.aliyuncs.com/api/v1/services/aigc/audio/asr",
            headers=headers,
            json=request_data,
            timeout=config.timeout if config.timeout > 0 else 300,
        )
        if response.status_code == 200:
            result = response.json()
            if result.get("output", {}).get("text"):
                subtitle_content = result["output"]["text"]
                with open(output_path, "w", encoding="utf-8") as f:
                    f.write(subtitle_content)
                logger.info(f"阿里云语音识别字幕生成成功: {output_path}")
                return output_path
            raise SpeechRecognitionError("阿里云语音识别返回结果为空")
        error_detail = (
            response.json().get("message", "未知错误")
            if response.headers.get("content-type", "").startswith("application/json")
            else response.text
        )
        raise SpeechRecognitionError(f"阿里云语音识别API调用失败: {response.status_code} - {error_detail}")
    except Exception as e:
        error_msg = f"阿里云语音识别生成字幕时发生错误: {e}"
        logger.error(error_msg)
        raise SpeechRecognitionError(error_msg)


def generate_subtitle_custom_api(
    extract_audio: Callable[[Path, Path], Path],
    video_path: Path,
    output_path: Path,
    config: SpeechRecognitionConfig,
) -> Path:
    """使用自定义API生成字幕"""
    if not config.custom_api_url or not config.custom_api_key:
        raise SpeechRecognitionError("自定义API配置不完整，请配置 custom_api_url 和 custom_api_key")
    try:
        logger.info(f"开始使用自定义API生成字幕: {video_path}")
        if not video_path.exists():
            raise SpeechRecognitionError(f"视频文件不存在: {video_path}")
        audio_path = extract_audio(video_path, output_path.parent)
        headers = {
            "Authorization": f"Bearer {config.custom_api_key}",
            "Content-Type": "audio/wav",
        }
        with open(audio_path, "rb") as audio_file:
            files = {"audio": audio_file}
            data = {
                "language": config.language.value if config.language != LanguageCode.AUTO else "auto",
                "format": config.output_format,
            }
            response = requests.post(
                f"{config.custom_api_url}/transcribe",
                headers=headers,
                files=files,
                data=data,
                timeout=config.timeout if config.timeout > 0 else 300,
            )
        if response.status_code == 200:
            subtitle_content = response.text
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(subtitle_content)
            logger.info(f"自定义API字幕生成成功: {output_path}")
            return output_path
        raise SpeechRecognitionError(f"自定义API调用失败: {response.status_code} - {response.text}")
    except Exception as e:
        error_msg = f"自定义API生成字幕时发生错误: {e}"
        logger.error(error_msg)
        raise SpeechRecognitionError(error_msg)
