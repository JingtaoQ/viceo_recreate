#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
给静音视频添加翻译后的对话音轨
python merge/add_audio.py video/mute/53_mute.mp4 output/merged_53.wav
已完成修改 - 使用统一文件管理器并返回JSON结果
"""
import os
import sys
import subprocess
import time
from pathlib import Path
import logging
from datetime import datetime

# 添加项目根目录到路径，导入统一文件管理器
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
from file.file_manager import get_file_manager

logger = logging.getLogger(__name__)
logger.setLevel(logging.ERROR) 

def create_log_file():
    """仅在出错时创建日志文件"""
    os.makedirs("logs", exist_ok=True)
    log_file = f"logs/add_audio_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    handler = logging.FileHandler(log_file, encoding='utf-8')
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return log_file

def enhance_audio_volume(input_audio, output_audio, volume_gain=5):
    try:
        command = [
            "ffmpeg", "-i", input_audio,
            "-af", f"volume={volume_gain}dB",
            "-y",
            output_audio
        ]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            create_log_file()
            logger.error(f"增强音频失败: {result.stderr}")
            return False
        return True
    except FileNotFoundError:
        create_log_file()
        logger.error("错误: 未找到ffmpeg。请确保ffmpeg已安装并添加到系统PATH中。")
        return False
    except Exception as e:
        create_log_file()
        logger.error(f"增强音频时发生错误: {str(e)}", exc_info=True)
        return False

def merge_video_audio(video_path, audio_path, output_path):
    try:
        command = [
            "ffmpeg", "-i", video_path,
            "-i", audio_path,
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest",
            "-y",
            output_path
        ]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            create_log_file()
            logger.error(f"合并失败: {result.stderr}")
            return False
        return True
    except FileNotFoundError:
        create_log_file()
        logger.error("错误: 未找到ffmpeg。请确保ffmpeg已安装并添加到系统PATH中。")
        return False
    except Exception as e:
        create_log_file()
        logger.error(f"合并时发生错误: {str(e)}", exc_info=True)
        return False

def add_audio_to_video(video_path: str, audio_path: str, output_path: str = None, 
                      volume_gain: int = 10, auto_upload: bool = True) -> dict:
    """
    给静音视频添加对话音轨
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
    
    if not os.path.isfile(audio_path):
        return file_manager.create_process_result(
            success=False,
            input_file=audio_path,
            error_message="音频文件不存在",
            processing_time=time.time() - start_time
        )
    
    video_stem = Path(video_path).stem
    temp_dir = file_manager.directories['temp']
    temp_dir.mkdir(parents=True, exist_ok=True)
    
    if output_path:
        final_output = output_path
    else:
        final_output = file_manager.get_intermediate_path(f"{video_stem}_with_dialogue.mp4")
    
    enhanced_audio_path = str(temp_dir / f"{video_stem}_enhanced.wav")
    
    try:
        print("正在增强音频音量...")
        if not enhance_audio_volume(audio_path, enhanced_audio_path, volume_gain):
            return file_manager.create_process_result(
                success=False,
                input_file=video_path,
                error_message="音频增强失败",
                processing_time=time.time() - start_time
            )
        
        print("正在合并视频和音频...")
        if not merge_video_audio(video_path, enhanced_audio_path, final_output):
            return file_manager.create_process_result(
                success=False,
                input_file=video_path,
                error_message="视频音频合并失败",
                processing_time=time.time() - start_time
            )
        
        processing_time = time.time() - start_time
        
        output_files = {
            "input_video": video_path,
            "input_audio": audio_path,
            "output_video": final_output,
            "enhanced_audio": enhanced_audio_path
        }
        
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
        
    finally:
        # 清理临时增强音频文件
        try:
            if os.path.exists(enhanced_audio_path):
                os.remove(enhanced_audio_path)
        except Exception as e:
            print(f"清理临时文件失败: {e}")

def main():
    if len(sys.argv) < 3:
        print("用法: python add_audio.py <视频文件> <音频文件> [音量增益dB]")
        sys.exit(1)

    video_path = sys.argv[1]
    audio_path = sys.argv[2]
    volume_gain = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    
    result = add_audio_to_video(video_path, audio_path, volume_gain=volume_gain)
    
    # 输出JSON结果
    import json
    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()