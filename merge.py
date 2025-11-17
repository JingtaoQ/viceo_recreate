#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
音频合成工具
支持JSON返回和火山云集成的音频合成功能
根据SRT时间戳合成WAV文件，正常流程静默，异常写入日志
"""

# 尝试导入FileManager
parent_dir = os.path.dirname(os.path.dirname(__file__))
sys.path.append(parent_dir)

try:
    from file_manager import FileManager
    FILE_MANAGER_AVAILABLE = True
except ImportError as e:
    print(f"警告: 无法导入FileManager: {e}")
    FILE_MANAGER_AVAILABLE = False
    FileManager = None
import os
import re
import subprocess
import json
import sys
import logging
import shutil
from datetime import datetime

log_file = "merge_audio_prod.log"
logger = logging.getLogger(__name__)
logger.setLevel(logging.CRITICAL)  
logger.handlers.clear()  

def get_error_handler():
    handler = logging.FileHandler(log_file, encoding='utf-8')
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    handler.setLevel(logging.CRITICAL)
    return handler

def log_error(message, exc_info=False):
    if not logger.handlers:
        logger.addHandler(get_error_handler())
    logger.critical(message, exc_info=exc_info)

def cleanup_temp_segments():
    """清理temp_segments目录中的所有临时文件"""
    temp_dir = 'temp_segments'
    if os.path.exists(temp_dir):
        try:
            shutil.rmtree(temp_dir)
        except Exception as e:
            log_error(f"清理临时文件失败: {str(e)}")

def parse_srt(srt_content):
    """解析SRT文件内容，返回时间戳和文本列表"""
    subtitles = []
    blocks = srt_content.strip().split('\n\n')
    for block in blocks:
        lines = block.split('\n')
        if len(lines) >= 3:
            time_line = lines[1]
            time_match = re.match(r'(\d+:\d+:\d+,\d+) --> (\d+:\d+:\d+,\d+)', time_line)
            if time_match:
                start_ms = time_to_milliseconds(time_match.group(1))
                end_ms = time_to_milliseconds(time_match.group(2))
                text = ' '.join(lines[2:])
                subtitles.append({'start': start_ms, 'end': end_ms, 'text': text})
    return subtitles

def time_to_milliseconds(time_str):
    h, m, s, ms = map(int, time_str.replace(',', ':').split(':'))
    return (h*3600 + m*60 + s)*1000 + ms

def get_audio_duration(file_path):
    try:
        cmd = ['ffprobe', '-v', 'quiet', '-print_format', 'json', '-show_format', file_path]
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)
        return float(data['format']['duration']) * 1000
    except Exception as e:
        log_error(f"获取音频时长失败: {file_path}, 错误: {str(e)}")
        return 0

def create_silent_wav(output_path, duration_seconds):
    try:
        subprocess.run([
            'ffmpeg', '-y', '-f', 'lavfi',
            '-i', f'anullsrc=r=44100:cl=mono',
            '-t', str(duration_seconds),
            '-q:a', '0', '-acodec', 'pcm_s16le',
            output_path
        ], capture_output=True, text=True, check=True)
    except Exception as e:
        log_error(f"创建静音文件失败: {output_path}, 错误: {str(e)}")

def synthesize_audio_with_srt(audio_files, subtitles, output_file, total_duration_ms=None):
    try:
        os.makedirs(os.path.dirname(output_file), exist_ok=True)
        temp_dir = 'temp_segments'
        os.makedirs(temp_dir, exist_ok=True)
        concat_file = os.path.join(temp_dir, 'concat_list.txt')

        if total_duration_ms is None and subtitles:
            total_duration_ms = subtitles[-1]['end'] + 1000

        if len(audio_files) != len(subtitles):
            min_count = min(len(audio_files), len(subtitles))
            audio_files = audio_files[:min_count]
            subtitles = subtitles[:min_count]

        with open(concat_file, 'w') as f:
            if subtitles and subtitles[0]['start'] > 0:
                silent_start = os.path.join(temp_dir, 'silent_start.wav')
                create_silent_wav(silent_start, subtitles[0]['start']/1000)
                f.write(f"file '{os.path.abspath(silent_start)}'\n")

            for i, (audio_file, subtitle) in enumerate(zip(audio_files, subtitles)):
                start_time = subtitle['start']/1000
                end_time = subtitle['end']/1000
                expected_duration = end_time - start_time
                duration_ms = get_audio_duration(audio_file)
                actual_duration = duration_ms/1000 if duration_ms > 0 else expected_duration

                temp_segment = os.path.join(temp_dir, f'segment_{i+1}.wav')
                speed_ratio = actual_duration / expected_duration if expected_duration > 0 else 1.0

                try:
                    if speed_ratio > 1:
                        # 加速音频
                        subprocess.run([
                            'ffmpeg', '-y', '-i', audio_file,
                            '-filter:a', f'atempo={speed_ratio}',
                            '-ac', '1', '-ar', '44100', '-f', 'wav', '-t', str(expected_duration),
                            temp_segment
                        ], capture_output=True, text=True, check=True)
                    else:
                        # 保持原速，可能需要补静音
                        temp_original = os.path.join(temp_dir, f'orig_{i+1}.wav')
                        subprocess.run([
                            'ffmpeg', '-y', '-i', audio_file,
                            '-ac', '1', '-ar', '44100', '-f', 'wav',
                            temp_original
                        ], capture_output=True, text=True, check=True)
                        silence_duration = expected_duration - actual_duration
                        if silence_duration > 0:
                            temp_silence = os.path.join(temp_dir, f'silence_{i+1}.wav')
                            create_silent_wav(temp_silence, silence_duration)
                            concat_txt = os.path.join(temp_dir, f'concat_{i+1}.txt')
                            with open(concat_txt, 'w') as cf:
                                cf.write(f"file '{os.path.abspath(temp_original)}'\n")
                                cf.write(f"file '{os.path.abspath(temp_silence)}'\n")
                            subprocess.run([
                                'ffmpeg', '-y', '-f', 'concat', '-safe', '0',
                                '-i', concat_txt, '-c', 'copy', temp_segment
                            ], capture_output=True, text=True, check=True)

                    f.write(f"file '{os.path.abspath(temp_segment)}'\n")

                    if i < len(subtitles)-1:
                        gap = (subtitles[i+1]['start'] - subtitle['end'])/1000
                        if gap > 0:
                            silent_gap = os.path.join(temp_dir, f'silent_gap_{i+1}.wav')
                            create_silent_wav(silent_gap, gap)
                            f.write(f"file '{os.path.abspath(silent_gap)}'\n")

                except Exception as e:
                    log_error(f"处理音频片段失败: {audio_file}, 错误: {str(e)}")
                    continue

            if subtitles:
                end_silence = (total_duration_ms - subtitles[-1]['end'])/1000
                if end_silence > 0:
                    silent_end = os.path.join(temp_dir, 'silent_end.wav')
                    create_silent_wav(silent_end, end_silence)
                    f.write(f"file '{os.path.abspath(silent_end)}'\n")

        subprocess.run([
            'ffmpeg', '-y', '-f', 'concat', '-safe', '0',
            '-i', concat_file, '-c', 'copy', output_file
        ], capture_output=True, text=True, check=True)

    except Exception as e:
        log_error(f"音频合成失败: {str(e)}", exc_info=True)

def get_audio_files_sorted(audio_directory):
    try:
        audio_files = []
        supported_ext = ['.wav', '.mp3', '.flac', '.ogg']
        for file in os.listdir(audio_directory):
            if any(file.lower().endswith(ext) for ext in supported_ext) and file.startswith('output_') and any(c.isdigit() for c in file):
                audio_files.append(file)
        def extract_number(filename):
            nums = re.findall(r'\d+', filename)
            return int(nums[0]) if nums else 0
        audio_files.sort(key=extract_number)
        return [os.path.join(audio_directory, f) for f in audio_files]
    except Exception as e:
        log_error(f"获取音频文件列表失败: {audio_directory}, 错误: {str(e)}")
        return []

def synthesize_audio_with_srt_with_json(srt_file_path, wav_directory, original_audio_path=None, output_dir=None, file_manager=None):
    """
    音频合成功能，支持JSON返回和火山云集成
    
    Args:
        srt_file_path: SRT字幕文件路径
        wav_directory: 音频文件目录
        original_audio_path: 原始音频文件路径（可选）
        output_dir: 输出目录，如果为None则使用临时目录
        file_manager: FileManager实例，如果为None则不集成火山云
    
    Returns:
        dict: 包含处理结果的JSON对象
    """
    result = {
        "status": "success",
        "message": "音频合成处理完成",
        "data": {
            "input_files": [
                {
                    "type": "subtitle_file",
                    "path": srt_file_path,
                    "description": "字幕文件"
                },
                {
                    "type": "audio_directory",
                    "path": wav_directory,
                    "description": "音频文件目录"
                }
            ],
            "output_files": [],
            "processing_time": 0,
            "synthesis_info": {
                "srt_file": srt_file_path,
                "wav_directory": wav_directory,
                "original_audio": original_audio_path,
                "subtitle_count": 0,
                "audio_files_count": 0
            },
            "timestamp": datetime.now().isoformat()
        }
    }
    
    start_total_time = datetime.now()
    
    try:
        # 检查输入文件
        if not os.path.isfile(srt_file_path):
            result["status"] = "error"
            result["message"] = f"找不到SRT文件: {srt_file_path}"
            return result
            
        if not os.path.isdir(wav_directory):
            result["status"] = "error"
            result["message"] = f"找不到音频目录: {wav_directory}"
            return result
        
        if original_audio_path and not os.path.isfile(original_audio_path):
            result["status"] = "error"
            result["message"] = f"找不到原始音频文件: {original_audio_path}"
            return result
        
        # 检查ffmpeg
        try:
            subprocess.run(['ffmpeg', '-version'], capture_output=True, check=True)
        except Exception as e:
            result["status"] = "error"
            result["message"] = f"ffmpeg不可用: {str(e)}"
            return result

        # 读取SRT文件
        srt_content = None
        for enc in ['utf-8', 'gbk']:
            try:
                with open(srt_file_path, 'r', encoding=enc) as f:
                    srt_content = f.read()
                break
            except Exception:
                continue

        if not srt_content:
            result["status"] = "error"
            result["message"] = f"无法读取SRT文件: {srt_file_path}"
            return result

        # 解析字幕和获取音频文件
        subtitles = parse_srt(srt_content)
        result["data"]["synthesis_info"]["subtitle_count"] = len(subtitles)
        
        wav_files = get_audio_files_sorted(wav_directory)
        result["data"]["synthesis_info"]["audio_files_count"] = len(wav_files)
        
        # 设置输出目录
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)
        else:
            if file_manager:
                output_dir = file_manager.get_output_dir("merge")
            else:
                output_dir = os.path.join(parent_dir, "merge")
            os.makedirs(output_dir, exist_ok=True)
        
        # 生成输出文件名
        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        if original_audio_path and os.path.exists(original_audio_path):
            base_name = os.path.basename(original_audio_path).split('.')[0]
        else:
            base_name = os.path.basename(wav_directory)
            match = re.search(r'\d+', base_name)
            number = match.group(0) if match else 'output'
            base_name = f"vocals_{number}"
        
        output_file = os.path.join(output_dir, f"{base_name}_{timestamp_str}.wav")

        # 计算总时长
        total_duration_ms = 0
        if original_audio_path and os.path.exists(original_audio_path):
            total_duration_ms = get_audio_duration(original_audio_path)
        elif subtitles:
            total_duration_ms = subtitles[-1]['end']
        
        # 进行音频合成
        synthesize_audio_with_srt(wav_files, subtitles, output_file, total_duration_ms)

        # 检查输出文件
        if os.path.exists(output_file):
            output_size = os.path.getsize(output_file) / (1024*1024)
            
            # 构建输出文件信息
            output_files = [
                {
                    "type": "merged_audio",
                    "path": output_file,
                    "url": None,
                    "description": f"合成音频文件，{output_size:.2f}MB",
                    "metadata": {
                        "size_mb": round(output_size, 2),
                        "base_name": base_name,
                        "timestamp": timestamp_str,
                        "subtitle_count": len(subtitles),
                        "audio_files_count": len(wav_files)
                    }
                }
            ]
            
            # 如果提供了file_manager，上传文件到火山云
            if file_manager:
                for file_info in output_files:
                    if os.path.exists(file_info["path"]):
                        try:
                            file_url = file_manager.upload_to_volc_and_get_url(
                                file_info["path"], 
                                os.path.basename(file_info["path"])
                            )
                            file_info["url"] = file_url
                        except Exception as e:
                            logging.warning(f"上传文件到火山云失败: {str(e)}")
                            file_info["url"] = None
            
            # 更新结果
            result["data"]["output_files"] = output_files
            result["data"]["processing_time"] = (datetime.now() - start_total_time).total_seconds()
            result["message"] = f"音频合成完成，输出文件: {os.path.basename(output_file)}"
            
        else:
            result["status"] = "error"
            result["message"] = f"合并失败，输出文件不存在: {output_file}"
            result["data"]["processing_time"] = (datetime.now() - start_total_time).total_seconds()
        
        return result
        
    except Exception as e:
        result["status"] = "error"
        result["message"] = f"音频合成过程中出错: {str(e)}"
        result["data"]["processing_time"] = (datetime.now() - start_total_time).total_seconds()
        log_error(f"音频合成处理出错: {str(e)}", exc_info=True)
        return result

def main():
    if len(sys.argv) < 3 or len(sys.argv) > 4:
        return

    srt_file_path = sys.argv[1]
    wav_directory = sys.argv[2]
    original_audio_path = sys.argv[3] if len(sys.argv) > 3 else None
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    if original_audio_path and os.path.exists(original_audio_path):
        base_name = os.path.basename(original_audio_path).split('.')[0]
    else:
        base_name = os.path.basename(wav_directory)
        match = re.search(r'\d+', base_name)
        number = match.group(0) if match else 'output'
        base_name = f"vocals_{number}"
    
    output_dir = "wav/merge"
    os.makedirs(output_dir, exist_ok=True)
    output_file = os.path.join(output_dir, f"{base_name}_{timestamp}.wav")

    try:
        subprocess.run(['ffmpeg', '-version'], capture_output=True, check=True)
    except Exception as e:
        log_error(f"ffmpeg不可用: {str(e)}")
        return

    srt_content = None
    for enc in ['utf-8', 'gbk']:
        try:
            with open(srt_file_path, 'r', encoding=enc) as f:
                srt_content = f.read()
            break
        except Exception:
            continue

    if not srt_content:
        log_error(f"无法读取SRT文件: {srt_file_path}")
        return

    subtitles = parse_srt(srt_content)
    wav_files = get_audio_files_sorted(wav_directory)

    total_duration_ms = 0
    if original_audio_path and os.path.exists(original_audio_path):
        total_duration_ms = get_audio_duration(original_audio_path)
    elif original_audio_path:
        log_error(f"原始音频文件不存在: {original_audio_path}")
    elif subtitles:
        total_duration_ms = subtitles[-1]['end']

    synthesize_audio_with_srt(wav_files, subtitles, output_file, total_duration_ms)

    if os.path.exists(output_file):
        output_size = os.path.getsize(output_file) / (1024*1024)
        print(f"合并完成！输出文件: {output_file}, 大小: {output_size:.2f} MB")
    else:
        log_error(f"合并失败，输出文件不存在: {output_file}")

if __name__ == "__main__":
    try:
        main()
    finally:
        cleanup_temp_segments()
