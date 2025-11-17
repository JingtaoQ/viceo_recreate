"""
SRT文件翻译工具（生产部署版）
支持JSON返回和火山云集成的字幕翻译功能
"""
import os
import sys
import argparse
import re
import time
import json
import datetime
import logging
from openai import OpenAI
from dotenv import load_dotenv
from pathlib import Path

# 添加file目录的父目录到路径以导入file_manager
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
sys.path.append(parent_dir)

try:
    from file.file_manager import FileManager
except ImportError:
    FileManager = None  

dotenv_path = os.path.join(os.path.dirname(__file__), "..", ".env")
load_dotenv(dotenv_path=dotenv_path)
API_KEY = os.environ.get("OPENAI_API_KEY")
if not API_KEY:
    raise ValueError("请在 .env 文件中设置 OPENAI_API_KEY")

log_file = "translate_prod.log"
logger = logging.getLogger(__name__)
logger.setLevel(logging.ERROR)  
handler = logging.FileHandler(log_file, encoding='utf-8')
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

class DoubaoTranslator:
    CHINESE_PATTERN = re.compile(r'[\u4e00-\u9fff]')

    def __init__(self, target_language="English", source_language="auto", segment_size=50):
        self.client = OpenAI(
            base_url="https://ark.cn-beijing.volces.com/api/v3",
            api_key=API_KEY
        )
        self.model = "doubao-1-5-pro-32k-250115"
        self.target_language = target_language
        self.source_language = source_language
        self.segment_size = segment_size

    def _remove_gender_tags(self, text):
        return re.sub(r'\[(female|male)\]', '', text)

    def _get_output_path(self, file_path, overwrite=False):
        timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        suffix = f"_translated_{self.target_language.lower()}"
        if not overwrite:
            suffix += f"_{timestamp}"
        return file_path.replace('.srt', f'{suffix}.srt')

    def _call_api(self, system_prompt, user_prompt, default_return=None, retries=3):
        for attempt in range(retries):
            try:
                completion = self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=0.1
                )
                translated_text = completion.choices[0].message.content.strip()
                return self._remove_gender_tags(translated_text)
            except Exception as e:
                logger.error(f"API调用错误 (尝试 {attempt+1}/{retries}): {str(e)}")
                time.sleep(1 + attempt * 2)
        logger.error("API调用失败，返回默认内容")
        return default_return

    def _translate_single_text(self, text):
        system_prompt = f"你是专业翻译助手，负责将SRT字幕文本简洁翻译成{self.target_language}，保持语义自然。"
        user_prompt = f"请翻译以下文本:\n{text}"
        return self._call_api(system_prompt, user_prompt, default_return=text)

    def _split_srt_content(self, srt_content):
        blocks = re.split(r'\n\s*\n', srt_content.strip())
        segments = []
        current_segment = []
        count = 0
        max_entries = self.segment_size

        for block in blocks:
            current_segment.append(block)
            count += 1
            if count >= max_entries:
                segments.append('\n\n'.join(current_segment))
                current_segment = []
                count = 0
        if current_segment:
            segments.append('\n\n'.join(current_segment))
        return segments

    def _translate_full_srt_content(self, srt_content):
        srt_segments = self._split_srt_content(srt_content)
        translated_segments = []

        print(f"将SRT文件分成 {len(srt_segments)} 段进行翻译...")

        for i, segment in enumerate(srt_segments):
            system_prompt = f"你是专业翻译助手，将SRT文本翻译成{self.target_language}，保持格式和时间戳。"
            user_prompt = f"请翻译以下SRT段落，保持SRT格式:\n{segment}"
            translated_segment = self._call_api(system_prompt, user_prompt, default_return=segment)
            translated_segments.append(translated_segment)

        translated = '\n\n'.join(translated_segments)
        translated = re.sub(r'\n\n+', '\n\n', translated)

        if self.CHINESE_PATTERN.search(translated):
            print("检测到未翻译中文，开始逐条翻译...")
            lines = translated.split('\n')
            result_lines = []
            i = 0
            while i < len(lines):
                if lines[i].strip().isdigit() and i + 2 < len(lines):
                    index = lines[i].strip()
                    timestamp = lines[i+1].strip()
                    text = lines[i+2].strip()
                    if self.CHINESE_PATTERN.search(text):
                        text = self._translate_single_text(text)
                    result_lines.extend([index, timestamp, text])
                    i += 3
                    while i < len(lines) and lines[i].strip() == '':
                        result_lines.append('')
                        i += 1
                else:
                    result_lines.append(lines[i])
                    i += 1
            translated = '\n'.join(result_lines)
            print("未翻译中文处理完成")
        return translated

    def translate_srt_file(self, file_path, overwrite=False):
        if not file_path.lower().endswith('.srt'):
            logger.error(f"文件 '{file_path}' 不是SRT格式")
            return None
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                srt_content = f.read()
            translated_content = self._translate_full_srt_content(srt_content)
            output_file = self._get_output_path(file_path, overwrite)
            with open(output_file, 'w', encoding='utf-8') as f:
                f.write(translated_content)
            return output_file
        except Exception as e:
            logger.error(f"翻译文件失败: {e}", exc_info=True)
            return None

    def translate_srt_with_json(self, file_path, target_language="English", source_language="auto", segment_size=50, file_manager=None):
        """
        SRT文件翻译功能，支持JSON返回和火山云集成
        """
        result = {
            "status": "success",
            "message": "字幕翻译处理完成",
            "data": {
                "input_file": file_path,
                "output_files": [],
                "processing_time": 0,
                "translation_info": {
                    "target_language": target_language,
                    "source_language": source_language,
                    "segment_size": segment_size
                },
                "timestamp": datetime.datetime.now().isoformat()
            }
        }
        
        start_total_time = time.time()
        
        try:
            if not os.path.isfile(file_path):
                result["status"] = "error"
                result["message"] = f"找不到SRT文件: {file_path}"
                return result
                
            if not file_path.lower().endswith('.srt'):
                result["status"] = "error"
                result["message"] = f"文件 '{file_path}' 不是SRT格式"
                return result
            
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    srt_content = f.read()
            except Exception as e:
                result["status"] = "error"
                result["message"] = f"SRT文件读取失败: {str(e)}"
                return result
            
            translated_content = self._translate_full_srt_content(srt_content)
            
            if file_manager:
                output_dir = file_manager.get_output_dir("srt")
            else:
                output_dir = os.path.join(parent_dir, "srt")
            
            os.makedirs(output_dir, exist_ok=True)
            
            base_name = os.path.splitext(os.path.basename(file_path))[0]
            timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
            output_filename = f"{base_name}_translated_{target_language.lower()}_{timestamp}.srt"
            output_path = os.path.join(output_dir, output_filename)
            
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(translated_content)
            
            output_files = [
                {
                    "type": "translated_srt",
                    "path": output_path,
                    "url": None,
                    "description": f"翻译后的字幕文件（{target_language}）",
                    "metadata": {
                        "target_language": target_language,
                        "source_language": source_language,
                        "original_file": file_path
                    }
                }
            ]
            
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
            
            result["data"]["output_files"] = output_files
            result["data"]["processing_time"] = round(time.time() - start_total_time, 2)
            result["message"] = f"字幕翻译到{target_language}成功"
            
            return result
            
        except Exception as e:
            result["status"] = "error"
            result["message"] = f"翻译过程中出错: {str(e)}"
            result["data"]["processing_time"] = round(time.time() - start_total_time, 2)
            logging.error(f"字幕翻译处理出错: {str(e)}")
            import traceback
            logging.error(traceback.format_exc())
            return result

def main():
    parser = argparse.ArgumentParser(description='SRT文件翻译工具（生产部署版）')
    parser.add_argument('file_path', help='SRT文件路径')
    parser.add_argument('-t', '--target', default='English', help='目标语言 (默认: English)')
    parser.add_argument('-s', '--source', default='auto', help='源语言 (默认: auto)')
    parser.add_argument('--segment-size', type=int, default=50, help='每段字幕条目数')
    parser.add_argument('--overwrite', action='store_true', help='是否覆盖已有输出文件')
    args = parser.parse_args()

    file_path = args.file_path
    if not os.path.exists(file_path):
        logger.error(f"文件 '{file_path}' 不存在")
        sys.exit(1)

    translator = DoubaoTranslator(
        target_language=args.target,
        source_language=args.source,
        segment_size=args.segment_size
    )
    output_file = translator.translate_srt_file(file_path, overwrite=args.overwrite)
    if output_file:
        print(f"翻译完成！输出文件：{output_file}")
    else:
        logger.error("翻译失败")
        sys.exit(1)

if __name__ == "__main__":
    main()