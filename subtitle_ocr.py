#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
硬字幕提取工具（基于SRT时间戳）
"""

import cv2
from paddleocr import PaddleOCR
import srt
from datetime import timedelta
import difflib
import os
import argparse
import time
import logging

logger = logging.getLogger("subtitle_prod")
logger.setLevel(logging.ERROR)  
log_handler = None

def create_error_log():
    global log_handler
    if log_handler:
        return
    os.makedirs("logs", exist_ok=True)
    log_file = f"logs/subtitle_error_{time.strftime('%Y%m%d_%H%M%S')}.log"
    log_handler = logging.FileHandler(log_file, encoding='utf-8')
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    log_handler.setFormatter(formatter)
    logger.addHandler(log_handler)
    return log_file

ROI_TOP_PERCENTAGE = 60
ROI_HEIGHT_PERCENTAGE = 30
ROI_LEFT_PERCENTAGE = 0
ROI_RIGHT_PERCENTAGE = 100
DEBUG_MODE = False 
MIN_SUBTITLE_DURATION = 0.5
MERGE_EXACT_DUPLICATES = False
CURRENT_DIR = os.getcwd()

print("初始化 PaddleOCR...")
ocr = PaddleOCR(lang='ch')
print("PaddleOCR 初始化完成")

def is_valid_text(text):
    text = text.strip()
    if not text or text.isspace():
        return False
    if len(text.strip()) < len(text) * 0.6:
        return False
    if text.isdigit() and len(text) < 2:
        return False
    if len(text) <= 3:
        invalid_special_chars = '#$%^&*()+=[]{}|:;"<>?/!@~`'
        if any(c in invalid_special_chars for c in text):
            return False
        chinese_count = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
        if chinese_count > 0 and chinese_count < len(text):
            non_chinese_chars = ''.join(c for c in text if not ('\u4e00' <= c <= '\u9fff'))
            allowed_punctuation = '，。！？；："\''
            cleaned_non_chinese = ''.join(c for c in non_chinese_chars if c not in allowed_punctuation)
            if cleaned_non_chinese:
                return False
    common_scene_texts = ['小心台阶', '小心地滑', '安全出口', '禁止吸烟', '出口']
    if text in common_scene_texts:
        return False
    has_chinese = any('\u4e00' <= c <= '\u9fff' for c in text)
    if not has_chinese and len(text) <= 4:
        return False
    return True

def smart_correct_text(text):
    if text.startswith('E '):
        text = text[2:]
    elif text.startswith('E') and len(text) > 1:
        text = text[1:]
    first_chinese_pos = -1
    for i, char in enumerate(text):
        if '\u4e00' <= char <= '\u9fff':
            first_chinese_pos = i
            break
    if first_chinese_pos > 0:
        prefix = text[:first_chinese_pos]
        suffix = text[first_chinese_pos:]
        chinese_count = sum(1 for c in suffix if '\u4e00' <= c <= '\u9fff')
        if chinese_count >= 2:
            prefix_has_alpha = any(c.isalpha() for c in prefix)
            prefix_has_digit = any(c.isdigit() for c in prefix)
            prefix_has_special = any(not (c.isalnum() or c.isspace()) for c in prefix)
            if not any('\u4e00' <= c <= '\u9fff' for c in prefix) and (prefix_has_alpha or prefix_has_digit or prefix_has_special) and len(prefix) <= 5:
                text = suffix.strip()
    if len(text) > 1:
        first_char = text[0]
        if not ('\u4e00' <= first_char <= '\u9fff') and not first_char.isalpha() and len(text) >= 2 and any('\u4e00' <= c <= '\u9fff' for c in text[1:]):
            text = text[1:].strip() if text[1] != ' ' else text[2:].strip()
    has_chinese = any('\u4e00' <= c <= '\u9fff' for c in text)
    has_english = any(c.isalpha() for c in text)
    has_digit = any(c.isdigit() for c in text)
    if has_chinese and (has_english or has_digit):
        chinese_only = ''.join(c for c in text if '\u4e00' <= c <= '\u9fff' or c in {' ', '，', '。', '？', '；'})
        if chinese_only and any('\u4e00' <= c <= '\u9fff' for c in chinese_only):
            text = chinese_only.strip()
    unwanted_punctuations = {'！', '!', '～', '~', '@', '#', '$', '%', '^', '&', '*', '(', ')', '_', '+', '=', '{', '}', '[', ']', '|', '\\', ':', '"', '<', '>', ',', '.', '/', '?', '`', '\'', '”', '“', '‘', '’', '—', '...'}
    text = ''.join(c for c in text if c not in unwanted_punctuations)
    import re
    text = re.sub(r'\s+', ' ', text).strip()
    return text

def get_sample_times(start_sec, end_sec):
    duration = end_sec - start_sec
    if duration <= 0.5:
        return [start_sec + duration * 0.3, start_sec + duration * 0.6]
    elif 0.5 < duration <= 1.5:
        return [start_sec + duration * 0.25, start_sec + duration * 0.5, start_sec + duration * 0.75,start_sec + duration * 0.9]
    else:
        return [start_sec + duration * 0.1, start_sec + duration * 0.2, start_sec + duration * 0.35, start_sec + duration * 0.5,start_sec + duration * 0.7, start_sec + duration * 0.85]

def recognize_frame(frame, roi_x_start, roi_y_start, roi_x_end, roi_y_end):
    try:
        subtitle_region = frame[roi_y_start:roi_y_end, roi_x_start:roi_x_end]
        ocr_input = subtitle_region.copy()
        enhanced = cv2.convertScaleAbs(subtitle_region, alpha=2.0, beta=20)
        gray = cv2.cvtColor(enhanced, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (3, 3), 0)
        binary = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                       cv2.THRESH_BINARY_INV, 15, 3)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        binary = cv2.morphologyEx(binary, cv2.MORPH_DILATE, kernel)
        binary = cv2.morphologyEx(binary, cv2.MORPH_ERODE, kernel)
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
        result = ocr.predict(ocr_input)
        texts = []
        if result:
            for line in result:
                if isinstance(line, list):
                    for item in line:
                        if isinstance(item, (list, tuple)) and len(item) >= 2:
                            if isinstance(item[0], str):
                                texts.append(item[0])
                        elif isinstance(item, dict):
                            if 'text' in item:
                                texts.append(item['text'])
                            elif 'rec_texts' in item:
                                rec_texts = item['rec_texts']
                                if isinstance(rec_texts, list):
                                    texts.extend(rec_texts)
                                elif isinstance(rec_texts, str):
                                    texts.append(rec_texts)
                elif isinstance(line, dict):
                    if 'text' in line:
                        texts.append(line['text'])
                    elif 'rec_texts' in line:
                        rec_texts = line['rec_texts']
                        if isinstance(rec_texts, list):
                            texts.extend(rec_texts)
                        elif isinstance(rec_texts, str):
                            texts.append(rec_texts)
        return ' '.join(texts).strip()
    except Exception as e:
        create_error_log()
        logger.error(f"识别帧失败: {e}", exc_info=True)
        return ''

def merge_similar_texts(texts):
    """合并相似的文本，优先选择最完整的文本"""
    if not texts:
        return ""
    
    unique_texts = list(set(texts))
    
    if len(unique_texts) == 1:
        return unique_texts[0]
    
    sorted_texts = sorted(unique_texts, key=len, reverse=True)
    
    for i, longer_text in enumerate(sorted_texts):
        for j, shorter_text in enumerate(sorted_texts):
            if i != j and shorter_text in longer_text:
                return longer_text
    
    # 检查相似度
    similarity_threshold = 0.8  
    base_text = sorted_texts[0]  # 使用最长的文本作为基准
    
    similarities = []
    for text in sorted_texts[1:]:
        similarity = difflib.SequenceMatcher(None, base_text, text).ratio()
        similarities.append(similarity)
    
    if similarities and sum(similarities) / len(similarities) >= similarity_threshold:
        return base_text
    
    return ""

def find_best_representative(texts):
    """从多个文本中找到最佳代表"""
    if not texts:
        return ""
    
    unique_texts = list(set(texts))
    
    # 如果只有一个文本，直接返回
    if len(unique_texts) == 1:
        return unique_texts[0]
    
    longest_text = max(unique_texts, key=len)
    
    from collections import Counter
    text_counts = Counter(texts)
    most_common_text = text_counts.most_common(1)[0][0]
    
    similarity = difflib.SequenceMatcher(None, longest_text, most_common_text).ratio()
    if similarity >= 0.7:
        return longest_text
    else:
        return most_common_text

def extract_subtitles_by_timestamp(video_path, srt_path, output_path):
    cap = None
    start_time = time.time()
    try:
        with open(srt_path, 'r', encoding='utf-8') as f:
            subtitles = list(srt.parse(f.read()))
    except Exception as e:
        create_error_log()
        logger.error(f"SRT加载失败: {e}", exc_info=True)
        return False, []

    try:
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise RuntimeError(f"无法打开视频: {video_path}")
        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        frame_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        ROI_Y_START = int(frame_height * ROI_TOP_PERCENTAGE / 100)
        ROI_Y_END = min(frame_height, ROI_Y_START + int(frame_height * ROI_HEIGHT_PERCENTAGE / 100))
        ROI_X_START = max(0, int(frame_width * ROI_LEFT_PERCENTAGE / 100))
        ROI_X_END = min(frame_width, int(frame_width * ROI_RIGHT_PERCENTAGE / 100))

        new_subtitles = []
        failed_count = 0
        success_count = 0

        total_subs = len(subtitles)
        progress_checkpoint = 0.1 
        next_progress = progress_checkpoint

        for idx, subtitle in enumerate(subtitles, 1):
            start_sec = subtitle.start.total_seconds()
            end_sec = subtitle.end.total_seconds()
            sample_times = get_sample_times(start_sec, end_sec)
            frame_results = []

            for sample_time in sample_times:
                frame_num = int(sample_time * fps)
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)
                ret, frame = cap.read()
                if ret:
                    text = recognize_frame(frame, ROI_X_START, ROI_Y_START, ROI_X_END, ROI_Y_END)
                    frame_results.append((frame_num, text))

            final_text = ""
            valid_results = [text for _, text in frame_results if is_valid_text(text)]
            if valid_results:
                if len(valid_results) == 1:
                    final_text = smart_correct_text(valid_results[0])
                    success_count += 1
                else:
                    merged_text = merge_similar_texts(valid_results)
                    if merged_text:
                        final_text = smart_correct_text(merged_text)
                        success_count += 1
                    else:
                        best_text = find_best_representative(valid_results)
                        final_text = smart_correct_text(best_text)
                        success_count += 1
            else:
                failed_count += 1

            new_subtitles.append(srt.Subtitle(index=idx, start=subtitle.start, end=subtitle.end, content=final_text))

            # 打印进度
            progress = idx / total_subs
            if progress >= next_progress or idx == total_subs:
                elapsed_time = time.time() - start_time
                if progress > 0:
                    estimated_total = elapsed_time / progress
                    remaining_time = estimated_total - elapsed_time
                else:
                    remaining_time = 0
                eta_str = time.strftime("%H:%M:%S", time.gmtime(remaining_time))
                print(f"处理进度: {progress*100:.0f}% ({idx}/{total_subs}), 预计剩余时间: {eta_str}")
                next_progress += progress_checkpoint

        duplicate_groups = []
        i = 0
        while i < len(new_subtitles):
            current_content = new_subtitles[i].content.strip()
            if current_content and i + 1 < len(new_subtitles) and new_subtitles[i+1].content.strip() == current_content:
                start_idx = i + 1 
                j = i + 1
                while j < len(new_subtitles) and new_subtitles[j].content.strip() == current_content:
                    j += 1
                end_idx = j
                duplicate_groups.append(list(range(start_idx, end_idx)))
                i = j
            else:
                i += 1

        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(srt.compose(new_subtitles))

        return True, duplicate_groups
    except Exception as e:
        create_error_log()
        logger.error(f"处理失败: {e}", exc_info=True)
        return False, []
    finally:
        if cap:
            cap.release()

def main():
    parser = argparse.ArgumentParser(description='硬字幕提取生产环境工具')
    parser.add_argument('video_path', help='视频文件路径')
    parser.add_argument('--srt', required=True, help='SRT时间戳文件路径')
    parser.add_argument('--output', '-o', default='./srt/ocr', help='字幕输出目录')
    args = parser.parse_args()

    output_dir = os.path.join(CURRENT_DIR, args.output)
    os.makedirs(output_dir, exist_ok=True)
    base_name = os.path.splitext(os.path.basename(args.srt))[0]
    output_path = os.path.join(output_dir, f"{base_name}_ocr.srt")

    success, duplicate_groups = extract_subtitles_by_timestamp(args.video_path, args.srt, output_path)
    if success:
        print(f"字幕提取完成，保存到 {output_path}")
        print(f"重复字幕组: {duplicate_groups}")
    else:
        print("字幕提取失败，请查看日志")

if __name__ == "__main__":
    main()