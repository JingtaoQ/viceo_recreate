#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
主程序 - 依次调用添加对话音轨、背景音乐和字幕的功能（生产环境）
python add_process_video.py video/input.mp4 audio/dialog.wav audio/background.wav srt/input.srt
已完成修改 - 使用统一文件管理器并返回JSON结果
"""

import os
import sys
import argparse
import logging
from datetime import datetime
import json
import time
from pathlib import Path

# 添加项目根目录到路径，导入统一文件管理器
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
from file.file_manager import get_file_manager

# 导入各处理模块
from add_audio import add_audio_to_video
from add_background_music import add_background_music
from add_subtitle import add_subtitle_to_video

logger = logging.getLogger(__name__)
logger.setLevel(logging.ERROR)  

def create_log_file():
    """仅在出错时创建日志文件"""
    os.makedirs("logs", exist_ok=True)
    log_file = f"logs/add_process_video_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    handler = logging.FileHandler(log_file, encoding='utf-8')
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return log_file

def merge_video_processing(video_path: str, dialog_audio_path: str = None, background_music_path: str = None, 
                          subtitle_path: str = None, output_path: str = None, auto_upload: bool = True) -> dict:
    start_time = time.time()
    file_manager = get_file_manager()
    
    try:
        # 验证输入文件
        if not os.path.isfile(video_path):
            return file_manager.create_process_result(
                success=False,
                input_file=video_path,
                error_message="视频文件不存在",
                processing_time=time.time() - start_time
            )
        
        # 生成输出路径
        video_stem = Path(video_path).stem
        if output_path:
            final_output = output_path
        else:
            final_output = file_manager.get_final_video_path(f"{video_stem}_complete.mp4")
        
        # 生成中间文件路径
        temp_video_path = file_manager.get_intermediate_path(f"{video_stem}_temp.mp4")
        final_video_path = file_manager.get_intermediate_path(f"{video_stem}_final.mp4")
        
        # 当前处理文件
        current_video = video_path
        
        print("步骤1/3: 添加对话音轨...")
        if dialog_audio_path and os.path.isfile(dialog_audio_path):
            result_audio = add_audio_to_video(current_video, dialog_audio_path, auto_upload=auto_upload)
            if not result_audio.get('success'):
                return file_manager.create_process_result(
                    success=False,
                    input_file=video_path,
                    error_message=f"添加对话音轨失败: {result_audio.get('error_message', '未知错误')}",
                    processing_time=time.time() - start_time
                )
            
            # 使用中间输出
            temp_video_with_dialog = result_audio['output_files']['output_video']
            if os.path.exists(temp_video_with_dialog):
                if os.path.exists(current_video) and current_video != video_path:
                    os.remove(current_video)
                current_video = temp_video_path
                os.rename(temp_video_with_dialog, current_video)
        else:
            print("跳过对话音轨添加（未提供或文件不存在）")
        
        print("步骤2/3: 添加背景音乐...")
        if background_music_path and os.path.isfile(background_music_path):
            result_bgm = add_background_music(current_video, background_music_path, auto_upload=auto_upload)
            if not result_bgm.get('success'):
                return file_manager.create_process_result(
                    success=False,
                    input_file=video_path,
                    error_message=f"添加背景音乐失败: {result_bgm.get('error_message', '未知错误')}",
                    processing_time=time.time() - start_time
                )
            
            # 使用最终输出
            temp_video_with_bgm = result_bgm['output_files']['output_video']
            if os.path.exists(temp_video_with_bgm):
                if os.path.exists(current_video) and current_video != video_path:
                    os.remove(current_video)
                current_video = final_video_path
                os.rename(temp_video_with_bgm, current_video)
        else:
            print("跳过背景音乐添加（未提供或文件不存在）")
        
        print("步骤3/3: 添加字幕...")
        if subtitle_path and os.path.isfile(subtitle_path):
            result_subtitle = add_subtitle_to_video(current_video, subtitle_path, auto_upload=auto_upload)
            if not result_subtitle.get('success'):
                return file_manager.create_process_result(
                    success=False,
                    input_file=video_path,
                    error_message=f"添加字幕失败: {result_subtitle.get('error_message', '未知错误')}",
                    processing_time=time.time() - start_time
                )
            
            final_video_with_subtitle = result_subtitle['output_files']['output_video']
        else:
            print("跳过字幕添加（未提供或文件不存在）")
            final_video_with_subtitle = current_video
        
        # 移动最终文件到目标位置
        if final_video_with_subtitle != final_output:
            if os.path.exists(final_output):
                os.remove(final_output)
            os.rename(final_video_with_subtitle, final_output)
        
        processing_time = time.time() - start_time
        
        # 构建结果
        output_files = {
            "input_video": video_path,
            "dialog_audio": dialog_audio_path,
            "background_music": background_music_path,
            "subtitle": subtitle_path,
            "final_video": final_output,
            "intermediate_files": []
        }
        
        # 添加中间文件信息
        if current_video != video_path and current_video != final_video_with_subtitle:
            output_files["intermediate_files"].append(current_video)
        
        # 如果启用了自动上传，上传最终视频到火山云并获取URL
        urls = {}
        if auto_upload and os.path.exists(final_output):
            video_url = file_manager.upload_to_volc_and_get_url(final_output, "video")
            if video_url:
                urls["final_video_url"] = video_url
                # 同时上传字幕文件
                if subtitle_path and os.path.exists(subtitle_path):
                    srt_url = file_manager.upload_to_volc_and_get_url(subtitle_path, "srt")
                    if srt_url:
                        urls["subtitle_url"] = srt_url
        
        return file_manager.create_process_result(
            success=True,
            input_file=video_path,
            output_files=output_files,
            urls=urls,
            processing_time=processing_time
        )
            
    except Exception as e:
        create_log_file()
        logger.error(f"视频处理时出错: {e}", exc_info=True)
        return file_manager.create_process_result(
            success=False,
            input_file=video_path,
            error_message=str(e),
            processing_time=time.time() - start_time
        )
    finally:
        # 清理临时文件
        try:
            file_manager.cleanup_temp_files()
        except Exception as e:
            print(f"警告: 清理临时文件时出错: {e}")

def main():
    parser = argparse.ArgumentParser(description='完整视频处理（生产环境）')
    parser.add_argument('video_path', help='输入视频文件路径')
    parser.add_argument('--dialog_audio', help='对话音轨文件路径')
    parser.add_argument('--background_music', help='背景音乐文件路径')
    parser.add_argument('--subtitle', help='字幕文件路径')
    parser.add_argument('--output', help='输出视频文件路径（可选）')
    
    args = parser.parse_args()
    
    result = merge_video_processing(
        args.video_path,
        dialog_audio_path=args.dialog_audio,
        background_music_path=args.background_music,
        subtitle_path=args.subtitle,
        output_path=args.output
    )
    
    # 输出JSON结果
    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
