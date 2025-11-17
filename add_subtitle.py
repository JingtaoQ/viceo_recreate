#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
为视频添加字幕的生产环境脚本
python add_subtitle_production.py video/input.mp4 srt/input.srt
已完成修改 - 使用统一文件管理器并返回JSON结果
"""

import os
import sys
import subprocess
import re
import time
from pathlib import Path
import argparse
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
    log_file = f"logs/add_subtitle_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    handler = logging.FileHandler(log_file, encoding='utf-8')
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return log_file

def check_ffmpeg_installed():
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True)
        return True
    except FileNotFoundError:
        print("错误: 未找到ffmpeg。请确保已安装并添加到系统PATH中。")
        return False

def clean_subtitle_content(content):
    cleaned_content = re.sub(r'\[(male|female)\]', '', content, flags=re.IGNORECASE)
    cleaned_content = re.sub(r'\s+', ' ', cleaned_content)
    cleaned_content = cleaned_content.replace(' .', '.').replace(' ,', ',').replace(' !', '!').replace(' ?', '?')
    lines = []
    for line in cleaned_content.splitlines():
        lines.append(line.strip() if line.strip() else '')
    return '\n'.join(lines)

def add_subtitle_to_video(video_path: str, subtitle_path: str, output_path: str = None, 
                         fontsize: int = 12, marginv: int = 30, marginl: int = 30, 
                         marginr: int = 30, alignment: int = 2, auto_upload: bool = True) -> dict:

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
    
    if not os.path.isfile(subtitle_path):
        return file_manager.create_process_result(
            success=False,
            input_file=subtitle_path,
            error_message="字幕文件不存在",
            processing_time=time.time() - start_time
        )
    
    video_stem = Path(video_path).stem
    
    # 生成输出路径
    if output_path:
        final_output = output_path
    else:
        final_output = file_manager.get_intermediate_path(f"{video_stem}_with_subtitle.mp4")
    
    temp_subtitle_path = None
    try:
        with open(subtitle_path, 'r', encoding='utf-8') as f:
            content = f.read()
        
        need_clean = re.search(r'\[(male|female)\]', content, flags=re.IGNORECASE)
        actual_subtitle_path = subtitle_path
        
        if need_clean:
            temp_subtitle_path = file_manager.get_temp_path("cleaned_subtitle.srt")
            cleaned_content = clean_subtitle_content(content)
            with open(temp_subtitle_path, 'w', encoding='utf-8') as f:
                f.write(cleaned_content)
            actual_subtitle_path = temp_subtitle_path
        
        subtitle_filter = (
            f"subtitles={actual_subtitle_path}:fontsdir=/System/Library/Fonts:"
            f"force_style='Fontsize={fontsize},MarginV={marginv},MarginL={marginl},MarginR={marginr},Alignment={alignment}'"
        )
        
        command = [
            "ffmpeg",
            "-i", video_path,
            "-vf", subtitle_filter,
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "23",
            "-c:a", "copy",
            "-y",
            final_output
        ]
        
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            create_log_file()
            logger.error(f"ffmpeg错误: {result.stderr}")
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
            "input_subtitle": subtitle_path,
            "output_video": final_output,
            "temp_subtitle": temp_subtitle_path
        }
        
        # 如果启用了自动上传，上传最终视频到火山云并获取URL
        urls = {}
        if auto_upload and os.path.exists(final_output):
            video_url = file_manager.upload_to_volc_and_get_url(final_output, "video")
            if video_url:
                urls["output_video_url"] = video_url
            # 同时上传字幕文件
            if os.path.exists(subtitle_path):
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
            
    except FileNotFoundError:
        create_log_file()
        logger.error("错误: 未找到ffmpeg或输入文件", exc_info=True)
        return file_manager.create_process_result(
            success=False,
            input_file=video_path,
            error_message="依赖未找到",
            processing_time=time.time() - start_time
        )
    except Exception as e:
        create_log_file()
        logger.error(f"添加字幕时出错: {e}", exc_info=True)
        return file_manager.create_process_result(
            success=False,
            input_file=video_path,
            error_message=str(e),
            processing_time=time.time() - start_time
        )
    finally:
        if temp_subtitle_path and os.path.exists(temp_subtitle_path):
            try:
                os.remove(temp_subtitle_path)
            except Exception as e:
                print(f"警告: 无法删除临时文件 {temp_subtitle_path}")

def main():
    if not check_ffmpeg_installed():
        sys.exit(1)
    
    parser = argparse.ArgumentParser(description='为视频添加字幕（生产环境）')
    parser.add_argument('video_path', help='输入视频文件路径')
    parser.add_argument('subtitle_path', help='输入字幕文件路径')
    parser.add_argument('output_path', nargs='?', help='输出视频文件路径（可选）')
    parser.add_argument('--fontsize', type=int, default=12, help='字幕字体大小（默认12）')
    parser.add_argument('--marginv', type=int, default=30, help='垂直边距（默认30）')
    parser.add_argument('--marginl', type=int, default=30, help='左边距（默认30）')
    parser.add_argument('--marginr', type=int, default=30, help='右边距（默认30）')
    parser.add_argument('--alignment', type=int, default=2, help='字幕对齐方式（默认2=底部居中）')
    
    args = parser.parse_args()
    
    result = add_subtitle_to_video(
        args.video_path, 
        args.subtitle_path, 
        args.output_path,
        fontsize=args.fontsize, 
        marginv=args.marginv,
        marginl=args.marginl, 
        marginr=args.marginr,
        alignment=args.alignment
    )
    
    # 输出JSON结果
    import json
    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()