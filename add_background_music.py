#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
为视频添加背景音乐的生产环境脚本
python merge_video/add_background_music.py video/handle/1_mute_with_audio.mp4 separated/htdemucs/2/no_vocals.wav
已完成修改 - 使用统一文件管理器并返回JSON结果
"""

import os
import sys
import subprocess
import time
from pathlib import Path
from datetime import datetime
import logging

# 添加项目根目录到路径，导入统一文件管理器
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
from file.file_manager import get_file_manager

logger = logging.getLogger(__name__)
logger.setLevel(logging.ERROR)  

def create_log_file():
    """在需要时创建日志文件"""
    os.makedirs("logs", exist_ok=True)
    log_file = f"logs/add_background_music_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    handler = logging.FileHandler(log_file, encoding='utf-8')
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return log_file

def has_audio_stream(video_path):
    try:
        command = [
            "ffprobe",
            "-v", "error",
            "-select_streams", "a",
            "-show_entries", "stream=index",
            "-of", "csv=p=0",
            video_path
        ]
        result = subprocess.run(command, capture_output=True, text=True)
        return len(result.stdout.strip()) > 0
    except Exception as e:
        create_log_file()
        logger.error(f"检查音频流时出错: {str(e)}", exc_info=True)
        return False

def add_background_music(video_path: str, music_path: str, output_path: str = None, 
                       main_volume: float = 1.0, music_volume: float = 0.5, auto_upload: bool = True) -> dict:
    """
    为视频添加背景音乐
    """
    start_time = time.time()
    file_manager = get_file_manager()
    
    # 验证输入文件
    if not os.path.isfile(video_path):
        return file_manager.create_process_result(
            success=False,
            input_file=video_path,
            error_message="视频文件不存在",
            processing_time=time.time() - start_time
        )
    
    if not os.path.isfile(music_path):
        return file_manager.create_process_result(
            success=False,
            input_file=music_path,
            error_message="背景音乐文件不存在",
            processing_time=time.time() - start_time
        )
    
    video_stem = Path(video_path).stem
    
    # 生成输出路径
    if output_path:
        final_output = output_path
    else:
        final_output = file_manager.get_intermediate_path(f"{video_stem}_with_music.mp4")
    
    try:
        video_has_audio = has_audio_stream(video_path)
        
        if video_has_audio:
            command = [
                "ffmpeg",
                "-i", video_path,
                "-i", music_path,
                "-filter_complex",
                f"[0:a]volume={main_volume}[main];[1:a]volume={music_volume}[music];[main][music]amix=inputs=2:duration=shortest:dropout_transition=2",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k",
                "-y",
                final_output
            ]
        else:
            command = [
                "ffmpeg",
                "-i", video_path,
                "-i", music_path,
                "-filter_complex",
                f"[1:a]volume={music_volume}",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k",
                "-shortest",
                "-y",
                final_output
            ]
        
        result = subprocess.run(command, capture_output=True, text=True)
        
        if result.returncode != 0:
            create_log_file()
            logger.error(f"添加背景音乐失败: {result.stderr}")
            return file_manager.create_process_result(
                success=False,
                input_file=video_path,
                error_message="ffmpeg处理失败",
                processing_time=time.time() - start_time
            )
        
        processing_time = time.time() - start_time
        
        # 构建输出文件信息
        output_files = {
            "input_video": video_path,
            "input_music": music_path,
            "output_video": final_output
        }
        
        # 如果启用了自动上传，上传最终视频到火山云并获取URL
        urls = {}
        if auto_upload and os.path.exists(final_output):
            video_url = file_manager.upload_to_volc_and_get_url(final_output, "video")
            if video_url:
                urls["output_video_url"] = video_url
        
        return file_manager.create_process_result(
            success=True,
            input_file=video_path,
            output_files=output_files,
            urls=urls,
            processing_time=processing_time
        )
            
    except Exception as e:
        create_log_file()
        logger.error(f"添加背景音乐时发生错误: {str(e)}", exc_info=True)
        return file_manager.create_process_result(
            success=False,
            input_file=video_path,
            error_message=str(e),
            processing_time=time.time() - start_time
        )

def main():
    if len(sys.argv) < 3:
        print("用法: python add_background_music.py <视频文件> <背景音乐文件>")
        sys.exit(1)
    
    video_path = sys.argv[1]
    music_path = sys.argv[2]

    main_volume = 0.7  
    music_volume = 2.0  
    
    result = add_background_music(video_path, music_path, main_volume=main_volume, music_volume=music_volume)
    
    # 输出JSON结果
    import json
    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()