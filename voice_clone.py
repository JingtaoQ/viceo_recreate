#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
音色克隆工具
支持JSON返回和火山云集成的音色克隆功能
通过上传wav音频和SRT字幕文件进行音色克隆，并返回火山云URL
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
import sys
import time
import datetime
import subprocess
import logging
from logging.handlers import RotatingFileHandler
from typing import List, Dict
from dotenv import load_dotenv
from fish_audio_sdk import Session, TTSRequest, ReferenceAudio

dotenv_path = os.path.join(os.path.dirname(__file__), "..",".env")
load_dotenv(dotenv_path=dotenv_path)
API_KEY = os.environ.get("FISH_AUDIO_API_KEY")
if not API_KEY:
    raise ValueError("请在 .env 文件中设置 FISH_AUDIO_API_KEY")

log_file = "voice_clone.log"
logger = logging.getLogger(__name__)
logger.setLevel(logging.ERROR)  # 默认INFO级别
handler = RotatingFileHandler(log_file, maxBytes=10*1024*1024, backupCount=5, encoding='utf-8')
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)
logger.addHandler(logging.StreamHandler())

class VoiceCloneTool:
    def __init__(self, api_key: str, base_url: str = None):
        self.api_key = api_key
        self.base_url = base_url
        self.session = Session(self.api_key, base_url=self.base_url) if base_url else Session(self.api_key)

    def load_wav_file(self, file_path: str) -> bytes:
        with open(file_path, "rb") as f:
            return f.read()

    def parse_srt_file(self, file_path: str) -> List[Dict]:
        subtitles = []
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            blocks = re.split(r'\n\s*\n', content.strip())  # 按空行分块，兼容异常SRT
            for block in blocks:
                lines = block.strip().split('\n')
                if len(lines) < 2:
                    continue
                index = int(lines[0]) if lines[0].isdigit() else None
                timestamp_line = lines[1]
                time_match = re.search(r'(\d+:\d+:\d+[,\.\d]+)\s*-->\s*(\d+:\d+:\d+[,\.\d]+)', timestamp_line)
                if time_match:
                    start_time = self._srt_time_to_seconds(time_match.group(1))
                    end_time = self._srt_time_to_seconds(time_match.group(2))
                    text = '\n'.join(lines[2:]) if len(lines) > 2 else ''
                    speaker_match = re.search(r'\[(female\d+|male\d+)\]\s*(.*)', text, re.DOTALL)
                    speaker = speaker_match.group(1) if speaker_match else None
                    if speaker_match:
                        text = speaker_match.group(2).strip()
                    subtitles.append({
                        'index': index,
                        'start_time': start_time,
                        'end_time': end_time,
                        'text': text.strip(),
                        'speaker': speaker
                    })
        except Exception as e:
            logger.error(f"SRT解析失败: {e}", exc_info=True)
        return subtitles

    def _srt_time_to_seconds(self, time_str: str) -> float:
        time_str = time_str.replace(',', '.')
        h, m, s = time_str.split(':')
        return int(h)*3600 + int(m)*60 + float(s)

    def extract_audio_segment(self, input_file: str, start_time: float, end_time: float, output_file: str):
        if start_time >= end_time:
            start_time, end_time = end_time, start_time
        cmd = ['ffmpeg', '-y', '-i', input_file, '-ss', f'{start_time:.3f}', '-to', f'{end_time:.3f}',
               '-c:a', 'pcm_s16le', '-ar', '44100', '-ac', '2', output_file]
        try:
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.CalledProcessError as e:
            logger.error(f"FFmpeg segment 生成失败: {e}")
            raise

    def normalize_audio_volume(self, input_file: str):
        normalized_file = f"{input_file}.normalized.wav"
        try:
            subprocess.run([
                'ffmpeg', '-y', '-i', input_file,
                '-af', 'loudnorm=I=-16:LRA=11:TP=-1.5',
                '-c:a', 'pcm_s16le', '-ar', '44100',
                normalized_file
            ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.replace(normalized_file, input_file)
        except Exception as e:
            logger.warning(f"音量归一化失败: {e}")
            if os.path.exists(normalized_file):
                os.remove(normalized_file)

    def detect_language(self, text: str) -> str:
        clean_text = ''.join(text.split())
        if not clean_text:
            return 'en'
        chinese_ratio = len(re.findall('[一-龥]', clean_text)) / len(clean_text)
        korean_ratio = len(re.findall('[가-힯]', clean_text)) / len(clean_text)
        if chinese_ratio > 0.3:
            return 'zh'
        elif korean_ratio > 0.3:
            return 'ko'
        else:
            return 'en'

    def _send_tts_request(self, request: TTSRequest, output_file: str):
        with open(output_file, "wb") as f:
            for chunk in self.session.tts(request):
                f.write(chunk)

    def generate_speech_with_reference(self, reference_audio: str, text: str, output_file: str, language: str = None, max_retries: int = 3):
        language = language or self.detect_language(text)
        retry_count = 0
        while retry_count <= max_retries:
            try:
                ref_audio = ReferenceAudio(audio=self.load_wav_file(reference_audio), text="")
                request = TTSRequest(text=text, references=[ref_audio], language=language)
                self._send_tts_request(request, output_file)
                self.normalize_audio_volume(output_file)
                return
            except Exception as e:
                retry_count += 1
                logger.warning(f"TTS请求失败，重试 {retry_count}/{max_retries}: {e}")
                time.sleep(2 * retry_count)
        raise Exception(f"TTS请求失败超过最大重试次数: {text[:30]}...")

    def process_srt_with_voice_clone(self, reference_audio: str, srt_file: str, output_dir: str):
        os.makedirs(output_dir, exist_ok=True)
        subtitles = self.parse_srt_file(srt_file)
        temp_dir = os.path.join(output_dir, "temp_segments")
        os.makedirs(temp_dir, exist_ok=True)
        output_files = []

        for i, subtitle in enumerate(subtitles):
            if not subtitle['text'].strip():
                continue
            segment_file = os.path.join(temp_dir, f"segment_{i+1:04d}.wav")
            self.extract_audio_segment(reference_audio, subtitle['start_time'], subtitle['end_time'], segment_file)
            output_file = os.path.join(output_dir, f"output_{i+1:04d}.wav")
            self.generate_speech_with_reference(segment_file, subtitle['text'], output_file)
            output_files.append(output_file)
            logger.debug(f"生成语音片段 {i+1}/{len(subtitles)}: {output_file}")

            # 删除临时片段
            if os.path.exists(segment_file):
                os.remove(segment_file)

        logger.info(f"处理完成，共生成 {len(output_files)} 个音频文件，目录: {output_dir}")
        # 删除临时文件夹
        if os.path.exists(temp_dir):
            try:
                os.rmdir(temp_dir)
            except:
                pass
        return output_files

    def process_srt_with_voice_clone_with_json(self, reference_audio: str, srt_file: str, output_dir: str = None, file_manager=None):
        """
        音色克隆功能，支持JSON返回和火山云集成
        
        Args:
            reference_audio: 参考音频文件路径
            srt_file: SRT字幕文件路径
            output_dir: 输出目录，如果为None则使用临时目录
            file_manager: FileManager实例，如果为None则不集成火山云
        
        Returns:
            dict: 包含处理结果的JSON对象
        """
        result = {
            "status": "success",
            "message": "音色克隆处理完成",
            "data": {
                "input_files": [
                    {
                        "type": "reference_audio",
                        "path": reference_audio,
                        "description": "参考音频文件"
                    },
                    {
                        "type": "subtitle_file", 
                        "path": srt_file,
                        "description": "字幕文件"
                    }
                ],
                "output_files": [],
                "processing_time": 0,
                "cloning_info": {
                    "reference_audio": reference_audio,
                    "srt_file": srt_file,
                    "subtitle_count": 0
                },
                "timestamp": datetime.datetime.now().isoformat()
            }
        }
        
        start_total_time = time.time()
        
        try:
            # 检查输入文件
            if not os.path.isfile(reference_audio):
                result["status"] = "error"
                result["message"] = f"找不到参考音频文件: {reference_audio}"
                return result
                
            if not os.path.isfile(srt_file):
                result["status"] = "error" 
                result["message"] = f"找不到SRT文件: {srt_file}"
                return result
            
            # 设置输出目录
            if output_dir:
                os.makedirs(output_dir, exist_ok=True)
            else:
                if file_manager:
                    output_dir = file_manager.get_output_dir("audio")
                else:
                    output_dir = os.path.join(parent_dir, "audio")
                os.makedirs(output_dir, exist_ok=True)
            
            # 生成时间戳子目录
            timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
            temp_dir = os.path.join(output_dir, f"voice_clone_{timestamp}")
            os.makedirs(temp_dir, exist_ok=True)
            
            # 解析字幕文件
            subtitles = self.parse_srt_file(srt_file)
            result["data"]["cloning_info"]["subtitle_count"] = len(subtitles)
            
            # 处理每个字幕段
            output_files = []
            temp_segment_dir = os.path.join(temp_dir, "temp_segments")
            os.makedirs(temp_segment_dir, exist_ok=True)
            
            for i, subtitle in enumerate(subtitles):
                if not subtitle['text'].strip():
                    continue
                    
                segment_file = os.path.join(temp_segment_dir, f"segment_{i+1:04d}.wav")
                self.extract_audio_segment(reference_audio, subtitle['start_time'], subtitle['end_time'], segment_file)
                
                output_file = os.path.join(temp_dir, f"output_{i+1:04d}.wav")
                self.generate_speech_with_reference(segment_file, subtitle['text'], output_file)
                
                output_files.append({
                    "type": "cloned_audio_segment",
                    "path": output_file,
                    "url": None,
                    "description": f"语音克隆片段 {i+1}",
                    "metadata": {
                        "index": i+1,
                        "text": subtitle['text'],
                        "start_time": subtitle['start_time'],
                        "end_time": subtitle['end_time']
                    }
                })
                
                logger.debug(f"生成语音片段 {i+1}/{len(subtitles)}: {output_file}")

                # 删除临时片段
                if os.path.exists(segment_file):
                    os.remove(segment_file)
            
            # 构建输出文件信息
            output_files_with_info = []
            
            # 主要输出目录文件
            output_files_with_info.append({
                "type": "voice_clone_directory",
                "path": temp_dir,
                "url": None,
                "description": f"音色克隆输出目录，包含 {len(output_files)} 个音频片段",
                "metadata": {
                    "total_segments": len(output_files),
                    "reference_audio": reference_audio,
                    "subtitle_file": srt_file
                }
            })
            
            # 添加所有音频片段
            output_files_with_info.extend(output_files)
            
            # 如果提供了file_manager，上传文件到火山云
            if file_manager:
                for file_info in output_files_with_info:
                    if file_info["type"] == "voice_clone_directory":
                        # 上传整个目录的压缩文件
                        import zipfile
                        zip_path = f"{file_info['path']}.zip"
                        with zipfile.ZipFile(zip_path, 'w') as zipf:
                            for root, dirs, files in os.walk(file_info['path']):
                                for file in files:
                                    file_path = os.path.join(root, file)
                                    arcname = os.path.relpath(file_path, file_info['path'])
                                    zipf.write(file_path, arcname)
                        
                        try:
                            file_url = file_manager.upload_to_volc_and_get_url(
                                zip_path, 
                                os.path.basename(zip_path)
                            )
                            file_info["url"] = file_url
                        except Exception as e:
                            logging.warning(f"上传目录到火山云失败: {str(e)}")
                            file_info["url"] = None
                    elif os.path.exists(file_info["path"]):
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
            result["data"]["output_files"] = output_files_with_info
            result["data"]["processing_time"] = round(time.time() - start_total_time, 2)
            result["message"] = f"音色克隆处理完成，共生成 {len(output_files)} 个音频片段"
            
            logger.info(f"处理完成，共生成 {len(output_files)} 个音频文件，目录: {temp_dir}")
            return result
            
        except Exception as e:
            result["status"] = "error"
            result["message"] = f"音色克隆处理过程中出错: {str(e)}"
            result["data"]["processing_time"] = round(time.time() - start_total_time, 2)
            logging.error(f"音色克隆处理出错: {str(e)}")
            import traceback
            logging.error(traceback.format_exc())
            return result

def main():
    import argparse
    parser = argparse.ArgumentParser(description="生产部署版音色克隆工具")
    parser.add_argument('--audio', required=True, help='参考音频文件')
    parser.add_argument('--srt', required=True, help='SRT字幕文件')
    parser.add_argument('--output-dir', help='输出目录')
    parser.add_argument('--base-url', default='https://api.fish.audio', help='自定义API端点URL')
    args = parser.parse_args()

    if not os.path.exists(args.audio) or not os.path.exists(args.srt):
        logger.error("音频文件或SRT文件不存在")
        sys.exit(1)

    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = args.output_dir or os.path.join(".", "output", timestamp)

    tool = VoiceCloneTool(API_KEY, base_url=args.base_url)
    try:
        files = tool.process_srt_with_voice_clone(args.audio, args.srt, output_dir)
    except Exception as e:
        logger.error(f"处理失败: {e}", exc_info=True)
        sys.exit(1)

if __name__ == "__main__":
    main()