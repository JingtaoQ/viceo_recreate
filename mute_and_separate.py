#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
视频静音并分离音轨工具
已完成修改 - 使用统一文件管理器并返回JSON结果
"""

import subprocess
import sys
import os
import time
from pathlib import Path
import logging
from datetime import datetime
from typing import Optional, Tuple

sys.path.append(os.path.dirname(__file__))
from file_manager import get_file_manager

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
_log_handler = None

def _ensure_logger():
    return logger


def check_dependencies() -> bool:
    """检查 ffmpeg 和 demucs 是否可用"""
    def check_cmd(cmd, name):
        try:
            subprocess.run(cmd, capture_output=True, text=True, check=True)
            return True
        except Exception:
            _ensure_logger().error(f"{name} 未安装或不可用。", exc_info=True)
            return False

    ffmpeg_ok = check_cmd(["ffmpeg", "-version"], "ffmpeg")
    demucs_ok = check_cmd(["demucs", "--help"], "demucs")

    return ffmpeg_ok and demucs_ok


def mute_video(input_path: Path, output_path: Path) -> bool:
    """生成静音视频"""
    try:
        cmd = [
            "ffmpeg", "-i", str(input_path),
            "-an", "-c:v", "copy", "-y",
            str(output_path)
        ]
        subprocess.run(cmd, capture_output=True, text=True, check=True)
        return True
    except subprocess.CalledProcessError as e:
        _ensure_logger().error(f"静音失败: {e}", exc_info=True)
        return False


def separate_audio(input_path: Path, file_manager) -> Tuple[Optional[Path], Optional[Path]]:
    """使用 Demucs 分离音轨"""
    try:
        audio_dir = Path(file_manager.directories['audio'])
        audio_dir.mkdir(parents=True, exist_ok=True)

        cmd = [
            "demucs", "--two-stems=vocals",
            "-o", str(audio_dir),
            str(input_path)
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)

        if result.returncode != 0:
            log_dir = Path("logs")
            log_dir.mkdir(exist_ok=True)
            log_file = log_dir / f"mute_and_separate_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
            file_handler = logging.FileHandler(log_file, encoding="utf-8")
            formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
            logger.error(f"Demucs 分离失败: 返回码 {result.returncode}")
            logger.error(f"stderr: {result.stderr}")
            return None, None

        file_num = input_path.stem
        
        vocals_filename = f"{file_num}_vocals.wav"
        no_vocals_filename = f"{file_num}_no_vocals.wav"
        
        output_vocals = Path(file_manager.get_audio_path(vocals_filename))
        output_no_vocals = Path(file_manager.get_audio_path(no_vocals_filename))
        
        demucs_output = audio_dir / "htdemucs" / file_num
        if not demucs_output.exists():
            alternative_path = audio_dir / f"{file_num}_htdemucs"
            if alternative_path.exists():
                demucs_output = alternative_path
            else:
                log_dir = Path("logs")
                log_dir.mkdir(exist_ok=True)
                log_file = log_dir / f"mute_and_separate_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
                file_handler = logging.FileHandler(log_file, encoding="utf-8")
                formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
                file_handler.setFormatter(formatter)
                logger.addHandler(file_handler)
                logger.error(f"找不到Demucs输出目录: {demucs_output} 或 {alternative_path}")
                return None, None
        
        vocals = demucs_output / "vocals.wav"
        no_vocals = demucs_output / "no_vocals.wav"
        
        if vocals.exists() and no_vocals.exists():
            import shutil
            shutil.copy2(vocals, output_vocals)
            shutil.copy2(no_vocals, output_no_vocals)
            
            try:
                htdemucs_root = demucs_output.parent  
                if htdemucs_root.name == 'htdemucs' and htdemucs_root.parent == audio_dir:
                    shutil.rmtree(htdemucs_root)
            except Exception:
                pass
                
            return output_vocals, output_no_vocals
        else:
            log_dir = Path("logs")
            log_dir.mkdir(exist_ok=True)
            log_file = log_dir / f"mute_and_separate_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
            file_handler = logging.FileHandler(log_file, encoding="utf-8")
            formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
            logger.error(f"音轨文件缺失: vocals.wav存在={vocals.exists()}, no_vocals.wav存在={no_vocals.exists()}")
            return None, None

    except Exception as e:
        log_dir = Path("logs")
        log_dir.mkdir(exist_ok=True)
        log_file = log_dir / f"mute_and_separate_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        logger.error(f"Demucs 分离过程中发生异常: {e}", exc_info=True)
        return None, None


def process_video(input_file: str, output_file: Optional[str] = None, auto_upload: bool = True) -> dict:
    """主处理函数（供 API 调用）"""
    start_time = time.time()
    input_path = Path(input_file)
    file_manager = get_file_manager()
    
    if not input_path.exists():
        _ensure_logger().error(f"输入文件不存在: {input_path}")
        return file_manager.create_process_result(
            success=False,
            input_file=str(input_path),
            error_message="输入文件不存在",
            processing_time=time.time() - start_time
        )

    # 生成统一的静音视频路径
    if output_file:
        output_path = Path(output_file)
    else:
        video_filename = f"{input_path.stem}_mute{input_path.suffix}"
        output_path = Path(file_manager.get_video_path(video_filename, "mute"))

    if not check_dependencies():
        return file_manager.create_process_result(
            success=False,
            input_file=str(input_path),
            error_message="依赖未安装",
            processing_time=time.time() - start_time
        )

    mute_ok = mute_video(input_path, output_path)
    if not mute_ok:
        return file_manager.create_process_result(
            success=False,
            input_file=str(input_path),
            error_message="静音失败",
            processing_time=time.time() - start_time
        )

    vocals, no_vocals = separate_audio(input_path, file_manager)
    
    # 构建输出文件字典
    output_files = {
        "mute_video": str(output_path),
        "vocals": str(vocals) if vocals else None,
        "no_vocals": str(no_vocals) if no_vocals else None
    }
    
    urls = {}
    if auto_upload and output_path.exists():
        mute_url = file_manager.upload_to_volc_and_get_url(str(output_path), "video")
        if mute_url:
            urls["mute_video_url"] = mute_url
    
    # 处理音频文件
    if vocals:
        urls["vocals_url"] = file_manager.get_audio_url(vocals.name)
        if auto_upload:
            vocals_url = file_manager.upload_to_volc_and_get_url(str(vocals), "audio")
            if vocals_url:
                urls["vocals_url"] = vocals_url
    
    if no_vocals:
        urls["no_vocals_url"] = file_manager.get_audio_url(no_vocals.name)
        if auto_upload:
            no_vocals_url = file_manager.upload_to_volc_and_get_url(str(no_vocals), "audio")
            if no_vocals_url:
                urls["no_vocals_url"] = no_vocals_url

    processing_time = time.time() - start_time
    
    if not (vocals and no_vocals):
        return file_manager.create_process_result(
            success=False,
            input_file=str(input_path),
            output_files=output_files,
            urls=urls,
            error_message="音轨分离失败",
            processing_time=processing_time
        )

    return file_manager.create_process_result(
        success=True,
        input_file=str(input_path),
        output_files=output_files,
        urls=urls,
        processing_time=processing_time
    )


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python mute_and_separate.py input_video.mp4 [output_video.mp4]")
        sys.exit(1)

    input_file = sys.argv[1]
    output_file = sys.argv[2] if len(sys.argv) > 2 else None
    result = process_video(input_file, output_file)
    
    import json
    print(json.dumps(result, ensure_ascii=False, indent=2))
