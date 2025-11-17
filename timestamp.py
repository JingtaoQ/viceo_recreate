"""
音频转时间戳脚本
python3 file/audio1107.py wav/10_vocals.wav 
"""
import os
import sys
import logging
import subprocess
import ssl
import time
import whisper
from datetime import datetime

# 禁用SSL证书验证以解决模型下载问题
try:
    ssl._create_default_https_context = ssl._create_unverified_context
except:
    pass

logging.basicConfig(
    level=logging.WARNING, 
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("audio_to_timestamp_optimized.log"),
        logging.StreamHandler()
    ]
)

def check_ffmpeg_installed():
    try:
        subprocess.run(["ffmpeg", "-version"], check=True, capture_output=True)
        return True
    except (subprocess.SubprocessError, FileNotFoundError):
        logging.error("错误: 未找到FFmpeg。请安装FFmpeg以支持音频格式转换。")
        return False

def format_time(seconds):
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    seconds_remainder = seconds % 60
    seconds_part = int(seconds_remainder)
    milliseconds = int((seconds_remainder - seconds_part) * 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds_part:02d},{milliseconds:03d}"

def smart_split_text(text, max_length=20):
    """智能分割文本，严格按照标点符号优先级分割"""
    if len(text) <= max_length:
        return [text]
    
    punctuation_priority = [
        ['。', '！', '？', '!', '?', '．'],  
        ['；', '，', '；', ',', '；'],        
        ['：', '、', ':', '：'],             
        [' ', '	', '　']                   
    ]
    
    sentence_endings = punctuation_priority[0]
    for i, char in enumerate(text):
        if char in sentence_endings and i > 0 and i < len(text) - 1:
            left_len = i + 1
            right_len = len(text) - left_len
            if left_len >= max_length // 2 and right_len >= max_length // 2:
                left_part = text[:i+1].strip()
                right_part = text[i+1:].strip()
                if left_part and right_part:
                    result = [left_part]
                    result.extend(smart_split_text(right_part, max_length))
                    return result
    
    for priority_level in punctuation_priority:
        mid_point = len(text) // 2
        for i in range(mid_point, len(text)):
            if text[i] in priority_level:
                if i >= max_length // 3 and (len(text) - i) >= max_length // 3:
                    left_part = text[:i+1].strip()
                    right_part = text[i+1:].strip()
                    if left_part and right_part:
                        result = [left_part]
                        result.extend(smart_split_text(right_part, max_length))
                        return result
        
        for i in range(mid_point-1, max_length//3, -1):
            if text[i] in priority_level:
                if i >= max_length // 3 and (len(text) - i) >= max_length // 3:
                    left_part = text[:i+1].strip()
                    right_part = text[i+1:].strip()
                    if left_part and right_part:
                        result = [left_part]
                        result.extend(smart_split_text(right_part, max_length))
                        return result

    split_pos = min(max_length, len(text) - max_length // 3)
    for i in range(split_pos, max(split_pos - 10, 0), -1):
        if text[i] in '，；：、 ,;:':
            split_pos = i + 1
            break
    
    left_part = text[:split_pos].strip()
    right_part = text[split_pos:].strip()
    
    result = [left_part]
    if right_part:
        result.extend(smart_split_text(right_part, max_length))
    
    return result

def generate_srt(transcript, output_path, include_text=True):
    if transcript is None:
        logging.error("transcript数据为None")
        return False
    if not isinstance(transcript, dict):
        logging.error(f"transcript数据类型错误: {type(transcript)}")
        return False
    if 'segments' not in transcript:
        logging.error("transcript中缺少segments字段")
        return False
    if not isinstance(transcript['segments'], list):
        logging.error(f"segments不是列表类型: {type(transcript['segments'])}")
        return False
    
    try:
        output_dir = os.path.dirname(output_path)
        if output_dir and not os.path.exists(output_dir):
            os.makedirs(output_dir)
            
        MAX_DURATION = 1.5
        MAX_TEXT_LENGTH = 10
        MIN_DURATION = 0.15
        MIN_TEXT_LENGTH = 1
        SHORT_SEGMENT_THRESHOLD = 0.2
        EPSILON = 0.01
        
        processed_segments = []
        if transcript['segments']:
            current_segment = transcript['segments'][0].copy()
            
            for i in range(1, len(transcript['segments'])):
                next_segment = transcript['segments'][i]
                current_duration = current_segment['end'] - current_segment['start']
                next_duration = next_segment['end'] - next_segment['start']
                
                if (current_duration < SHORT_SEGMENT_THRESHOLD and 
                    next_duration < SHORT_SEGMENT_THRESHOLD and
                    next_segment['start'] - current_segment['end'] < 0.15):
                    current_segment['end'] = next_segment['end']
                    current_segment['text'] += ' ' + next_segment['text'].strip()
                    
                    if 'words' in current_segment and 'words' in next_segment:
                        current_segment['words'].extend(next_segment['words'])
                else:
                    processed_segments.append(current_segment)
                    current_segment = next_segment.copy()
            
            processed_segments.append(current_segment)
        else:
            processed_segments = transcript['segments']
        
        with open(output_path, 'w', encoding='utf-8') as f:
            srt_counter = 1
            for segment_idx, segment in enumerate(processed_segments):
                start_time = segment.get('start', 0)
                end_time = segment.get('end', 0)
                text = segment.get('text', '').strip()
                words = segment.get('words', [])
                duration = end_time - start_time

                if not text or len(text) < MIN_TEXT_LENGTH or duration < MIN_DURATION:
                    continue
                
                if end_time <= start_time + EPSILON:
                    logging.warning(f"修正无效时间戳: {start_time:.2f} -> {end_time:.2f}")
                    end_time = start_time + MIN_DURATION
                    duration = end_time - start_time
                
                needs_split = duration > MAX_DURATION or len(text) > MAX_TEXT_LENGTH
                
                if needs_split:
                    text_parts = smart_split_text(text, MAX_TEXT_LENGTH)
                    current_time = start_time
                    cleaned_text = ''.join(c for c in text if c.strip())
                    for i, part in enumerate(text_parts):
                        if not part.strip():
                            continue
                        cleaned_part = ''.join(c for c in part.strip() if c.strip())
                        part_ratio = len(cleaned_part) / len(cleaned_text)
                        part_duration = max(MIN_DURATION, part_ratio * duration)
                        part_end_time = current_time + part_duration
                        if i == len(text_parts) - 1:
                            part_end_time = end_time
                        elif part_end_time > end_time:
                            part_end_time = end_time
                        f.write(f"{srt_counter}\n")
                        f.write(f"{format_time(current_time)} --> {format_time(part_end_time)}\n")
                        if include_text:
                            f.write(f"{part}\n")
                        else:
                            f.write("\n")
                        f.write("\n")
                        srt_counter += 1
                        current_time = part_end_time
                else:
                    f.write(f"{srt_counter}\n")
                    f.write(f"{format_time(start_time)} --> {format_time(end_time)}\n")
                    if include_text and text:
                        f.write(f"{text}\n")
                    else:
                        f.write("\n")
                    f.write("\n")
                    srt_counter += 1
    
        return True
        
    except Exception as e:
        logging.error(f"生成SRT文件时出错: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return False

def transcribe_audio_optimized(audio_path, config_name="default"):
    configs = {
        "default": {
            "model": "medium",
            "no_speech_threshold": 0.4,
            "logprob_threshold": -1.0,
            "compression_ratio_threshold": 2.5
        }
    }
    
    config = configs.get(config_name, configs["default"])
    
    try:
        start_time = time.time()
        os.environ["WHISPER_CACHE_DIR"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")
        model = whisper.load_model(config["model"], device="cpu")
        
        transcribe_params = {
            "fp16": False,
            "no_speech_threshold": config["no_speech_threshold"],
            "logprob_threshold": config["logprob_threshold"],
            "compression_ratio_threshold": config["compression_ratio_threshold"],
            "condition_on_previous_text": True,
            "word_timestamps": True,
            "temperature": 0.0,
            "beam_size": 5,
            "suppress_tokens": [-1],
            "without_timestamps": False,
            "max_initial_timestamp": 1.0,
        }
        
        result = model.transcribe(audio_path, **transcribe_params)
        return result
        
    except Exception as e:
        logging.error(f"音频转录过程中出错: {str(e)}")
        return None

def ensure_wav_format(input_path):
    _, ext = os.path.splitext(input_path)
    ext = ext.lower()
    
    if ext == '.wav':
        return input_path
    
    output_wav_path = os.path.splitext(input_path)[0] + '_converted.wav'
    
    try:
        subprocess.run([
            "ffmpeg", "-i", input_path,
            "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
            output_wav_path
        ], check=True, capture_output=True)
        return output_wav_path
    except subprocess.CalledProcessError:
        logging.error("音频格式转换失败")
        return None

def main():
    start_total_time = time.time()
    
    audio_path = sys.argv[1]
    config_name = sys.argv[2] if len(sys.argv) == 3 else "default"
    
    if not os.path.isfile(audio_path):
        logging.error(f"错误: 找不到音频文件: {audio_path}")
        sys.exit(1)
    
    if not check_ffmpeg_installed():
        sys.exit(1)
    
    wav_path = ensure_wav_format(audio_path)
    if not wav_path:
        sys.exit(1)
    
    transcript = transcribe_audio_optimized(wav_path, config_name)
    if not transcript:
        sys.exit(1)

    srt_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "srt")
    os.makedirs(srt_dir, exist_ok=True)
    
    base_name = os.path.splitext(os.path.basename(audio_path))[0]
    if base_name.endswith("_vocals"):
        base_name = base_name[:-7]
    
    srt_with_text = os.path.join(srt_dir, f"{base_name}_with_text.srt")
    srt_without_text = os.path.join(srt_dir, f"{base_name}_no_text.srt")
    
    if not generate_srt(transcript, srt_with_text, include_text=True):
        logging.error("生成带文本的SRT文件失败")
        if wav_path != audio_path and os.path.exists(wav_path):
            os.remove(wav_path)
        sys.exit(1)
    
    if not generate_srt(transcript, srt_without_text, include_text=False):
        logging.error("生成无文本的SRT文件失败")
        if wav_path != audio_path and os.path.exists(wav_path):
            os.remove(wav_path)
        sys.exit(1)
    
    if wav_path != audio_path and os.path.exists(wav_path):
        os.remove(wav_path)
    print(f"SRT文件生成成功:\n带文本: {srt_with_text}\n无文本: {srt_without_text}")

if __name__ == "__main__":
    main()
