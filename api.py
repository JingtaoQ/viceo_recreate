import os
import sys
import time
import json
import uuid
import glob
import shutil
import hashlib
import random
import logging
import tempfile
import threading
import subprocess
import string
import argparse
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from flask import Flask, request, jsonify
from flask_cors import CORS
import requests

log_dir = 'logs'
os.makedirs(log_dir, exist_ok=True)
logger = logging.getLogger('api_refactored')
logger.setLevel(logging.INFO)
formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
sh = logging.StreamHandler()
sh.setFormatter(formatter)
logger.addHandler(sh)
fh = logging.FileHandler(os.path.join(log_dir, f'api_{time.strftime("%Y%m%d_%H%M%S")}.log'))
fh.setFormatter(formatter)
logger.addHandler(fh)

db_initialized = False
try:
    from database import init_db, get_db, close_db  
    try:
        db_initialized = init_db()
        logger.info("数据库初始化: %s", db_initialized)
    except Exception as e:
        logger.warning("数据库 init_db() 调用失败: %s", e)
        db_initialized = False
except Exception:
    logger.warning("未找到 database 模块，使用空数据库行为。")
    def init_db(): return False
    def get_db(): return None
    def close_db(): return None
    db_initialized = False

try:
    sys.path.append(os.path.dirname(__file__))
    from volc_tos import upload_file_to_tos
    VOLC_TOS_AVAILABLE = True
    logger.info("volc_tos 模块已加载")
except Exception:
    VOLC_TOS_AVAILABLE = False
    def upload_file_to_tos(path, *args, **kwargs):
        logger.warning("火山云TOS不可用，返回本地路径")
        return path

# 火山云文件上传功能
try:
    from volcengine.util.Functions import Function 
    from volcengine.vod.VodService import VodService 
    from volcengine.vod.models.request.request_vod_pb2 import VodUploadMediaRequest 
    VOLC_VOD_AVAILABLE = True
except ImportError:
    VOLC_VOD_AVAILABLE = False
    logger.warning("火山云VOD SDK不可用，部分上传功能将不可用")

class VolcCloudUpload:
    def __init__(self):
        if not VOLC_VOD_AVAILABLE:
            logger.warning("火山云VOD SDK不可用，VolcCloudUpload功能不可用")
            self.vod_service = None
            return
            
        self.ak = 'AKLTOWVjY2YzMmY0YjcwNDRlZWJhYjZiMWYzODBiZjI5Y2Y'
        self.sk = 'T1dZNVkyRmtNemt6TlRrMk5HVTBNMkV4WmpoaE56ZzROekF4TTJZNE9XUQ=='
        self.userId = 'user_api'
        self.appid = '492080'
        self.space_name = 'duanju-overseas-media'
        
        self.video_dir = 'video-process/video'
        self.audio_dir = 'video-process/audio'
        self.srt_dir = 'video-process/srt'
        
        self.vod_service = VodService()
        
        self.vod_service.set_ak(self.ak)
        self.vod_service.set_sk(self.sk)

    def _generate_random_name(self, original_name):
        random_chars = ''.join(random.choices(string.ascii_letters + string.digits, k=8))
        md5_hash = hashlib.md5(random_chars.encode('utf-8')).hexdigest()
        
        name, ext = os.path.splitext(original_name)
        return f"{name}_{md5_hash}{ext}"

    def upload_video(self, file_path, file_name=None):
        """
        上传视频文件到火山云并返回访问URL
        
        Args:
            file_path (str): 本地视频文件路径
            file_name (str, optional): 上传后的文件名，如果为None则使用原文件名
            
        Returns:
            str: 上传后的访问URL，失败返回None
        """
        if not self.vod_service:
            logger.error("火山云VOD服务不可用")
            return None
            
        if not os.path.exists(file_path):
            logger.error(f"文件不存在: {file_path}")
            return None
            
        file_extension = os.path.splitext(file_path)[1].lower()
        if file_extension not in ['.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv']:
            logger.error(f"不支持的视频格式: {file_extension}")
            return None
            
        if file_name is None:
            base_name = os.path.splitext(os.path.basename(file_path))[0]
            file_name = self._generate_random_name(base_name + file_extension)
        
        upload_path = f"{self.video_dir}/{file_name}"
        
        logger.info(f"开始上传视频: {file_path}")
        logger.info(f"目标目录: {self.video_dir}")
        logger.info(f"上传路径: {upload_path}")
        
        try:
            # 创建上传请求 
            req = VodUploadMediaRequest()
            req.SpaceName = self.space_name
            req.FilePath = file_path
            req.FileName = upload_path
            req.FileExtension = file_extension
            req.CallbackArgs = ''
            req.StorageClass = 1
            req.UploadHostPrefer = ''
            
            get_meta_function = Function.get_meta_func()
            snapshot_function = Function.get_snapshot_func(2.3)  
            req.Functions = json.dumps([get_meta_function, snapshot_function])
            
            logger.info("正在上传...")
            resp = self.vod_service.upload_media(req)
            
            if resp.ResponseMetadata.Error.Code == '':
                data = resp.Result.Data
                logger.info("视频上传成功!")
                
                video_url = f"https://media-videocdn.juhaokanya.com/video-process/video/{file_name}"
                logger.info(f"视频访问URL: {video_url}")
                return video_url
            else:
                logger.error(f"视频上传失败: {resp.ResponseMetadata.Error}")
                logger.error(f"请求ID: {resp.ResponseMetadata.RequestId}")
                return None
                
        except Exception as e:
            logger.error(f"视频上传过程中发生错误: {str(e)}")
            return None
    
    def upload_srt(self, file_path, file_name=None):
        """
        上传SRT字幕文件到火山云并返回访问URL
        """
        if not self.vod_service:
            logger.error("火山云VOD服务不可用")
            return None
            
        if not os.path.exists(file_path):
            logger.error(f"文件不存在: {file_path}")
            return None
            
        file_extension = os.path.splitext(file_path)[1].lower()
        if file_extension != '.srt':
            logger.error(f"不支持的字幕格式: {file_extension}，只支持.srt格式")
            return None
            
        if file_name is None:
            base_name = os.path.splitext(os.path.basename(file_path))[0]
            file_name = self._generate_random_name(base_name + file_extension)
        
        upload_path = f"{self.srt_dir}/{file_name}"
        
        logger.info(f"开始上传字幕: {file_path}")
        logger.info(f"目标目录: {self.srt_dir}")
        logger.info(f"上传路径: {upload_path}")
        
        try:
            # 创建上传请求 
            req = VodUploadMediaRequest()
            req.SpaceName = self.space_name
            req.FilePath = file_path
            req.FileName = upload_path
            req.FileExtension = file_extension
            req.CallbackArgs = ''
            req.StorageClass = 1
            req.UploadHostPrefer = ''
            
            req.Functions = json.dumps([])
            
            logger.info("正在上传...")
            resp = self.vod_service.upload_media(req)
            
            if resp.ResponseMetadata.Error.Code == '':
                data = resp.Result.Data
                logger.info("字幕上传成功!")
                
                srt_url = f"https://media-videocdn.juhaokanya.com/video-process/srt/{file_name}"
                logger.info(f"字幕访问URL: {srt_url}")
                return srt_url
            else:
                logger.error(f"字幕上传失败: {resp.ResponseMetadata.Error}")
                logger.error(f"请求ID: {resp.ResponseMetadata.RequestId}")
                return None
                
        except Exception as e:
            logger.error(f"字幕上传过程中发生错误: {str(e)}")
            return None

    def upload_audio(self, file_path, file_name=None):
        """
        上传音频文件到火山云并返回访问URL
        """
        if not self.vod_service:
            logger.error("火山云VOD服务不可用")
            return None
            
        if not os.path.exists(file_path):
            logger.error(f"文件不存在: {file_path}")
            return None
            
        file_extension = os.path.splitext(file_path)[1].lower()
        if file_extension not in ['.mp3', '.wav', '.aac', '.flac']:
            logger.error(f"不支持的音频格式: {file_extension}")
            return None
            
        if file_name is None:
            base_name = os.path.splitext(os.path.basename(file_path))[0]
            file_name = self._generate_random_name(base_name + file_extension)
        
        upload_path = f"{self.audio_dir}/{file_name}"
        
        logger.info(f"开始上传音频: {file_path}")
        logger.info(f"目标目录: {self.audio_dir}")
        logger.info(f"上传路径: {upload_path}")
        
        try:
            # 创建上传请求 
            req = VodUploadMediaRequest()
            req.SpaceName = self.space_name
            req.FilePath = file_path
            req.FileName = upload_path
            req.FileExtension = file_extension
            req.CallbackArgs = ''
            req.StorageClass = 1
            req.UploadHostPrefer = ''
            
            req.Functions = json.dumps([])
            
            logger.info("正在上传...")
            resp = self.vod_service.upload_media(req)
            
            if resp.ResponseMetadata.Error.Code == '':
                data = resp.Result.Data
                logger.info("音频上传成功!")
                
                audio_url = f"https://media-videocdn.juhaokanya.com/video-process/audio/{file_name}"
                logger.info(f"音频访问URL: {audio_url}")
                return audio_url
            else:
                logger.error(f"音频上传失败: {resp.ResponseMetadata.Error}")
                logger.error(f"请求ID: {resp.ResponseMetadata.RequestId}")
                return None
                
        except Exception as e:
            logger.error(f"音频上传过程中发生错误: {str(e)}")
            return None

app = Flask(__name__)
CORS(app)
app.config['JSON_AS_ASCII'] = False

SUPPORTED_LANGUAGES = ['Chinese', 'English', 'Japanese', 'Korean', 'Spanish', 'French', 'German', 'Indonesian']
TASK_CALLBACK_URL = os.environ.get('TASK_CALLBACK_URL', '')  # optional front-end callback

def ok(message='success', data=None):
    return jsonify({'code': 0, 'message': message, 'data': data})

def fail(message='error', code=1, data=None):
    return jsonify({'code': code, 'message': message, 'data': data or {}})

def generate_task_no(prefix='task'):
    timestamp_ms = int(time.time() * 1000)
    rand = ''.join(random.choices('abcdefghijklmnopqrstuvwxyz0123456789', k=8))
    md5 = hashlib.md5(rand.encode()).hexdigest()[:8]
    return f"{prefix}_{timestamp_ms}_{md5}"

def is_url(path):
    return isinstance(path, str) and path.startswith(('http://', 'https://'))

def check_file_or_url(path, allowed_extensions=None):
    if not path:
        return False, "路径不能为空"
    if not is_url(path):
        return False, f"只支持URL格式: {path}"
    if allowed_extensions:
        parsed = urlparse(path)
        _, ext = os.path.splitext(parsed.path)
        if ext:
            if ext.lower() not in allowed_extensions:
                return False, f"文件类型不支持: {ext}"
    return True, ""

def ensure_log_file():
    return

def run_script(script_path, args, cwd=None, timeout=None):
    cmd = [sys.executable, script_path] + args
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd or os.path.dirname(script_path), timeout=timeout)
        if proc.returncode != 0:
            ensure_log_file()
            logger.error("脚本执行失败: %s", ' '.join(cmd))
            logger.error("stderr: %s", proc.stderr)
            return False, proc.stdout, proc.stderr
        return True, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        ensure_log_file()
        logger.error("脚本执行超时: %s", ' '.join(cmd))
        return False, "", "脚本执行超时"
    except Exception as e:
        ensure_log_file()
        logger.exception("run_script 异常")
        return False, "", str(e)

def extract_json_output(stdout, start_marker=None, end_marker=None):
    cleaned = stdout.strip()
    if start_marker and end_marker:
        import re
        pattern = re.compile(f'{re.escape(start_marker)}(.*?){re.escape(end_marker)}', re.DOTALL)
        m = pattern.search(cleaned)
        if m:
            return json.loads(m.group(1))
    try:
        import re
        json_pat = re.compile(r'\{(?:[^{}]|(?R))*\}', re.DOTALL)
    except Exception:
        json_pat = re.compile(r'\{[^\{\}]*\}', re.DOTALL)
    matches = json_pat.findall(cleaned)
    for m in matches:
        try:
            return json.loads(m)
        except Exception:
            continue
    # fallback
    if '{' in cleaned and '}' in cleaned:
        first = cleaned.find('{')
        last = cleaned.rfind('}')
        try:
            return json.loads(cleaned[first:last+1])
        except Exception:
            pass
    raise ValueError("未找到JSON输出")

def find_latest_srt_file(base_name, output_dir, number=None):
    patterns = []
    if number:
        patterns += [f'*{number}*_ocr.srt', f'*{number}*_volc.srt']
    patterns += [
        f'{base_name}_ocr.srt',
        f'{base_name}_volc.srt',
        f'*{base_name}*_ocr.srt',
        f'*{base_name}*_volc.srt'
    ]
    for pat in patterns:
        files = glob.glob(os.path.join(output_dir, pat))
        if files:
            files.sort(key=os.path.getmtime, reverse=True)
            return files[0]
    all_srt = glob.glob(os.path.join(output_dir, '*.srt'))
    if all_srt:
        all_srt.sort(key=os.path.getmtime, reverse=True)
        return all_srt[0]
    return None

class DBWrapper:
    @staticmethod
    def insert_task(task_no, task_type, task_data, response_data=None, status=1):
        try:
            # 直接调用database模块中的insert_task函数
            import database
            return database.insert_task(task_no, task_type, task_data, response_data, status)
        except Exception as e:
            logger.warning("insert_task 失败: %s", e)
        return False

    @staticmethod
    def update_task_status(task_no, status):
        try:
            # 直接调用database模块中的update_task_status函数
            import database
            return database.update_task_status(task_no, status)
        except Exception as e:
            logger.warning("update_task_status 失败: %s", e)
        return False

    @staticmethod
    def update_task_error(task_no, error_msg):
        try:
            # 直接调用database模块中的update_task_status函数来更新错误信息
            import database
            return database.update_task_status(task_no, 4, error_message=error_msg)  # 4=failed状态
        except Exception as e:
            logger.warning("update_task_error 失败: %s", e)

    @staticmethod
    def update_task_result(task_no, result, local_path=None):
        try:
            # 直接调用database模块中的update_task_status函数来更新结果
            import database
            return database.update_task_status(task_no, 3, output_data=result)  # 3=completed状态
        except Exception as e:
            logger.warning("update_task_result 失败: %s", e)

    @staticmethod
    def get_task(task_no):
        try:
            # 使用database模块中的get_task函数
            import database
            return database.get_task(task_no)
        except Exception as e:
            logger.warning("get_task 失败: %s", e)
        return None

    @staticmethod
    def update_task_end_time(task_no):
        try:
            # 直接调用database模块中的update_task_status函数
            import database
            return database.update_task_status(task_no, 3)  # 设置为完成状态，会自动设置end_at时间
        except Exception as e:
            logger.warning("update_task_end_time 失败: %s", e)

def upload_to_tos(path, tos_path=None, bucket=None, expire_hours=24):
    if not VOLC_TOS_AVAILABLE:
        logger.debug("TOS not available, return local path")
        return path
    try:
        return upload_file_to_tos(path, tos_path=tos_path, bucket=bucket, expire_hours=expire_hours)
    except Exception as e:
        logger.exception("upload_to_tos 失败")
        return path

class TaskManager:
    def __init__(self, max_workers=6, worker_threads=4):
        self.queue = []
        self.queue_lock = threading.Lock()
        self.executor = ThreadPoolExecutor(max_workers=max_workers)
        self.task_status = {}  
        self.worker_threads = []
        for _ in range(worker_threads):
            t = threading.Thread(target=self._worker_loop, daemon=True)
            t.start()
            self.worker_threads.append(t)
        logger.info("TaskManager 初始化: workers=%s, threads=%s", max_workers, worker_threads)

    def add_task(self, task_type, task_data, task_no):
        task_id = str(uuid.uuid4())
        entry = {'task_id': task_id, 'task_type': task_type, 'task_data': task_data, 'task_no': task_no, 'submit_time': time.time()}
        with self.queue_lock:
            self.queue.append(entry)
            self.task_status[task_id] = {'status': 'queued', 'task_no': task_no, 'task_type': task_type}
        logger.info("任务已入队: %s type=%s no=%s", task_id, task_type, task_no)
        return task_id

    def _worker_loop(self):
        while True:
            try:
                entry = None
                with self.queue_lock:
                    if self.queue:
                        entry = self.queue.pop(0)
                if not entry:
                    time.sleep(0.2)
                    continue
                future = self.executor.submit(self._execute_task, entry)
                future.add_done_callback(lambda f, tid=entry['task_id']: self._task_done_callback(f, tid))
                self.task_status[entry['task_id']]['status'] = 'running'
            except Exception as e:
                logger.exception("worker_loop 异常")

    def _execute_task(self, entry):
        task_type = entry['task_type']
        task_data = entry['task_data']
        task_no = entry['task_no']
        start_time = time.time()
        temp_files = []
        dbconn = None

        type_map = {1: 'ocr', 2: 'translate', 3: 'output', 'ocr': 'ocr', 'translate': 'translate', 'output': 'output'}
        normalized = type_map.get(task_type, task_type)
        logger.info("执行任务 %s [%s] type=%s", task_no, entry['task_id'], normalized)
        try:
            if db_initialized:
                try:
                    dbconn = get_db()
                except Exception as e:
                    logger.warning("获取db连接失败: %s", e)

            if normalized == 'ocr':
                result = self._process_ocr(task_data, task_no, dbconn, temp_files)
            elif normalized == 'translate':
                result = self._process_translate(task_data, task_no, dbconn, temp_files)
            elif normalized == 'output':
                result = self._process_output(task_data, task_no, dbconn, temp_files)
            else:
                raise RuntimeError(f"未知任务类型: {task_type}")

            return result
        except Exception as e:
            logger.exception("任务执行异常")
            err = {'success': False, 'error': str(e)}
            if dbconn:
                DBWrapper.update_task_error(task_no, str(e))
                DBWrapper.update_task_status(task_no, 4)
            return err
        finally:
            for f in temp_files:
                try:
                    if os.path.isfile(f):
                        os.remove(f)
                    elif os.path.isdir(f):
                        shutil.rmtree(f)
                    logger.debug("已清理临时文件: %s", f)
                except Exception:
                    logger.debug("无法清理临时文件: %s", f)
            logger.info("任务 %s 完成, 耗时 %.2f s", task_no, time.time()-start_time)

    def _task_done_callback(self, future, task_id):
        try:
            res = future.result()
            self.task_status[task_id] = res
            logger.info("任务回调: %s => %s", task_id, 'success' if res.get('success') else 'failed')
        except Exception as e:
            logger.exception("任务回调异常: %s", e)

    def _process_ocr(self, task_data, task_no, dbconn, temp_files):
        start_time = time.time()
        video_url = task_data.get('video_url') or task_data.get('source')
        if dbconn:
            DBWrapper.update_task_status(task_no, 2)
        if not video_url:
            err = "缺少必要参数: video_url"
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        logger.info("[%s] 开始下载视频: %s", task_no, video_url)
        download_dir = os.path.join(os.path.dirname(__file__), 'downloads')
        os.makedirs(download_dir, exist_ok=True)
        ok, local_video = download_file_from_url(video_url, download_dir)
        if not ok:
            err = f"视频下载失败: {local_video}"
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}
        temp_files.append(local_video)
        logger.info("[%s] 视频下载完成: %s", task_no, local_video)

        script1 = os.path.join(os.path.dirname(__file__), 'file', 'mute_and_separate.py')
        ok_run, stdout, stderr = run_script(script1, [local_video], timeout=300)
        if not ok_run:
            err = f'视频处理失败: {stderr or stdout}'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        try:
            mute_output = extract_json_output(stdout)
        except Exception as e:
            err = f'解析视频处理输出失败: {e}'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        mute_video_path = os.path.abspath(mute_output.get('output_mute_video'))
        vocals_path = os.path.abspath(mute_output.get('vocals'))
        temp_files.extend([mute_video_path, vocals_path])

        script2 = os.path.join(os.path.dirname(__file__), 'file', 'timestamp.py')
        ok_run, stdout, stderr = run_script(script2, [vocals_path], timeout=600)
        if not ok_run:
            err = f'时间戳生成失败: {stderr or stdout}'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}
        try:
            timestamp_output = extract_json_output(stdout)
        except Exception as e:
            err = f'解析时间戳输出失败: {e}'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        srt_path = os.path.abspath(timestamp_output.get('srt_path'))
        temp_files.append(srt_path)

        script3 = os.path.join(os.path.dirname(__file__), 'file', 'volc_ocr.py')
        output_dir = os.path.join(os.path.dirname(__file__), 'srt', 'ocr')
        os.makedirs(output_dir, exist_ok=True)
        ok_run, stdout, stderr = run_script(script3, [mute_video_path, '--srt', srt_path, '--output', output_dir], timeout=900)
        if not ok_run:
            err = f'OCR识别失败: {stderr or stdout}'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        try:
            ocr_output = extract_json_output(stdout, "=====JSON_OUTPUT_START=====", "=====JSON_OUTPUT_END=====")
        except Exception as e:
            err = f'OCR脚本输出解析失败: {e}'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        ocr_file = ocr_output.get('output_file')
        if not ocr_file or not os.path.exists(ocr_file):
            err = "OCR输出文件不存在"
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        total_time = round(time.time() - start_time, 2)
        result_data = {'srt_path': ocr_file, 'total_time': total_time}
        DBWrapper.update_task_result(task_no, result_data, ocr_file)
        DBWrapper.update_task_status(task_no, 3)
        logger.info("[%s] OCR 完成: %s", task_no, ocr_file)
        return {'success': True, 'data': result_data}

    def _process_translate(self, task_data, task_no, dbconn, temp_files):
        start_time = time.time()
        srt_url = task_data.get('srt_url') or task_data.get('source_file_url')
        target_language = task_data.get('target_language', task_data.get('target', 'English'))

        if dbconn:
            DBWrapper.update_task_status(task_no, 2)

        if not srt_url:
            err = '缺少必要参数: srt_url或source_file_url'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        valid, msg = check_file_or_url(srt_url, allowed_extensions=['.srt'])
        if not valid:
            DBWrapper.update_task_error(task_no, msg)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': msg}

        # download srt
        download_dir = os.path.join(os.path.dirname(__file__), 'downloads')
        os.makedirs(download_dir, exist_ok=True)
        ok, local_srt = download_file_from_url(srt_url, download_dir)
        if not ok:
            err = f'SRT文件下载失败: {local_srt}'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}
        temp_files.append(local_srt)

        # run translate.py
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'file', 'translate.py')
        ok_run, stdout, stderr = run_script(script, [local_srt, '--target', target_language])
        if not ok_run:
            err = "翻译服务内部错误"
            if "文件不存在" in (stderr or ''):
                err = "字幕文件不存在"
            elif "不是SRT格式" in (stderr or ''):
                err = "文件不是SRT格式"
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        base = os.path.splitext(os.path.basename(local_srt))[0]
        translated_path = find_latest_srt_file(base, os.path.dirname(local_srt))
        if not translated_path:
            translated_path = find_latest_srt_file(base, os.path.join(os.path.dirname(__file__), 'downloads'))
        if not translated_path:
            err = '翻译完成但未找到输出文件'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        srt_url_result = translated_path
        if VOLC_TOS_AVAILABLE:
            try:
                uploaded = upload_to_tos(translated_path, expire_hours=24)
                if uploaded and uploaded != translated_path:
                    srt_url_result = uploaded
            except Exception as e:
                logger.warning("上传TOS失败，回退本地路径: %s", e)
                srt_url_result = translated_path

        total_time = round(time.time() - start_time, 2)
        result_data = {
            'translated_file': srt_url_result,
            'local_translated_file': translated_path,
            'original_file': srt_url,
            'target_language': target_language,
            'total_time': total_time
        }
        DBWrapper.update_task_result(task_no, result_data, translated_path)
        DBWrapper.update_task_status(task_no, 3)
        logger.info("[%s] 翻译完成: %s", task_no, translated_path)
        return {'success': True, 'data': result_data}

    def _process_output(self, task_data, task_no, dbconn, temp_files):
        start_time = time.time()
        if dbconn:
            DBWrapper.update_task_status(task_no, 2)

        mute_video_url = task_data.get('mute_video_url', task_data.get('mute_video') or task_data.get('video_url', ''))
        subtitle_url = task_data.get('subtitle_url', task_data.get('subtitle') or task_data.get('subtitle_url', ''))
        bgm_url = task_data.get('bgm_url', task_data.get('bgm') or '')

        if not mute_video_url:
            err = '缺少必要参数: mute_video_url'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}
        if not subtitle_url:
            err = '缺少必要参数: subtitle_url'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        ok, msg = check_file_or_url(mute_video_url, allowed_extensions=['.mp4', '.avi', '.mov'])
        if not ok:
            DBWrapper.update_task_error(task_no, msg)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': msg}

        ok, msg = check_file_or_url(subtitle_url, allowed_extensions=['.srt'])
        if not ok:
            DBWrapper.update_task_error(task_no, msg)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': msg}

        if bgm_url:
            ok, msg = check_file_or_url(bgm_url, allowed_extensions=['.wav', '.mp3', '.aac'])
            if not ok:
                DBWrapper.update_task_error(task_no, msg)
                DBWrapper.update_task_status(task_no, 4)
                return {'success': False, 'error': msg}

        temp_dir = tempfile.mkdtemp(prefix=f"task_{task_no}_")
        temp_files.append(temp_dir)
        ok, local_mute_video = download_file_from_url(mute_video_url, temp_dir)
        if not ok:
            err = '下载静音视频文件失败'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}
        temp_files.append(local_mute_video)

        ok, local_subtitle = download_file_from_url(subtitle_url, temp_dir)
        if not ok:
            err = '下载字幕文件失败'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}
        temp_files.append(local_subtitle)

        local_bgm = None
        if bgm_url:
            ok, local_bgm = download_file_from_url(bgm_url, temp_dir)
            if not ok:
                err = '下载背景音乐文件失败'
                DBWrapper.update_task_error(task_no, err)
                DBWrapper.update_task_status(task_no, 4)
                return {'success': False, 'error': err}
            temp_files.append(local_bgm)

        output_dir = os.path.join(os.path.dirname(__file__), 'video', 'fin')
        os.makedirs(output_dir, exist_ok=True)
        process_id = time.strftime("%Y%m%d_%H%M%S")
        video_stem = os.path.splitext(os.path.basename(local_mute_video))[0]

        video_with_music = local_mute_video
        if local_bgm:
            music_output = os.path.join(output_dir, f"{video_stem}_with_music_{process_id}.mp4")
            bgm_script = os.path.join(os.path.dirname(__file__), 'merge', 'add_background_music.py')
            if not os.path.exists(bgm_script):
                err = '背景音乐处理脚本不存在'
                DBWrapper.update_task_error(task_no, err)
                DBWrapper.update_task_status(task_no, 4)
                return {'success': False, 'error': err}
            ok_run, stdout, stderr = run_script(bgm_script, [local_mute_video, local_bgm, music_output])
            if not ok_run:
                err = f'添加背景音乐失败: {stderr or stdout}'
                DBWrapper.update_task_error(task_no, err)
                DBWrapper.update_task_status(task_no, 4)
                return {'success': False, 'error': err}
            video_with_music = music_output

        final_output = os.path.join(output_dir, f"{video_stem}_final_{process_id}.mp4")
        subtitle_script = os.path.join(os.path.dirname(__file__), 'merge', 'add_subtitle.py')
        if not os.path.exists(subtitle_script):
            err = '字幕处理脚本不存在'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        fontsize = str(task_data.get('fontsize', 12))
        marginv = str(task_data.get('marginv', 30))
        marginl = str(task_data.get('marginl', 30))
        marginr = str(task_data.get('marginr', 30))
        alignment = str(task_data.get('alignment', 2))

        ok_run, stdout, stderr = run_script(subtitle_script, [
            video_with_music, local_subtitle, final_output,
            '--fontsize', fontsize,
            '--marginv', marginv,
            '--marginl', marginl,
            '--marginr', marginr,
            '--alignment', alignment
        ])
        if not ok_run:
            if local_bgm and os.path.exists(video_with_music) and video_with_music != local_mute_video:
                try:
                    os.remove(video_with_music)
                except Exception:
                    pass
            err = f'添加字幕失败: {stderr or stdout}'
            DBWrapper.update_task_error(task_no, err)
            DBWrapper.update_task_status(task_no, 4)
            return {'success': False, 'error': err}

        if local_bgm and os.path.exists(video_with_music) and video_with_music != local_mute_video:
            try:
                os.remove(video_with_music)
            except Exception:
                pass

        finish_time = time.strftime('%Y-%m-%d %H:%M:%S')
        total_time = round(time.time() - start_time, 2)

        video_url = final_output
        if VOLC_TOS_AVAILABLE:
            try:
                uploaded = upload_to_tos(final_output)
                if uploaded and uploaded != final_output:
                    video_url = uploaded
            except Exception:
                video_url = final_output

        result_data = {'output_file': video_url, 'local_output_file': final_output, 'finish_time': finish_time, 'total_time': total_time}
        DBWrapper.update_task_result(task_no, result_data, final_output)
        DBWrapper.update_task_status(task_no, 3)
        logger.info("[%s] 输出视频任务完成: %s", task_no, final_output)
        return {'success': True, 'data': result_data}

def download_file_from_url(url, output_dir=None, timeout=300):
    try:
        if not output_dir:
            output_dir = tempfile.gettempdir()
        os.makedirs(output_dir, exist_ok=True)
        parsed = urlparse(url)
        filename = os.path.basename(parsed.path)
        if not filename or '.' not in filename:
            filename = f"downloaded_{time.strftime('%Y%m%d_%H%M%S')}.bin"
        local_path = os.path.join(output_dir, filename)
        with requests.get(url, stream=True, timeout=timeout) as r:
            r.raise_for_status()
            with open(local_path, 'wb') as f:
                for chunk in r.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
        logger.info("下载文件成功: %s -> %s", url, local_path)
        return True, local_path
    except Exception as e:
        logger.exception("下载失败")
        return False, str(e)

task_manager = TaskManager(max_workers=6, worker_threads=4)


@app.route('/')
def index():
    return ok('Hello', {'status': 'running'})

@app.route('/ocr-srt', methods=['POST'])
def ocr_srt():
    raw = request.get_json(silent=True) or []
    task = raw if isinstance(raw, list) else [raw]
    if len(task) > 1:
        results = []
        for t in task:
            task_no = generate_task_no('ocr')
            if db_initialized:
                try:
                    DBWrapper.insert_task(task_no, 1, t)
                except Exception as e:
                    logger.warning("插入任务记录失败: %s", e)
            if not isinstance(t, dict):
                DBWrapper.update_task_error(task_no, '任务数据格式错误，应为字典类型')
                results.append({'task_id': task_no, 'status': 'failed', 'message': '任务数据格式错误，应为字典类型'})
                continue
            video_url = t.get('video_url', '')
            if not video_url:
                DBWrapper.update_task_error(task_no, '缺少必要参数: video_url')
                results.append({'task_id': task_no, 'status': 'failed', 'message': '缺少必要参数: video_url'})
                continue
            valid, msg = check_file_or_url(video_url)
            if not valid:
                DBWrapper.update_task_error(task_no, msg)
                results.append({'task_id': task_no, 'status': 'failed', 'message': msg})
                continue
            if db_initialized:
                DBWrapper.update_task_status(task_no, 2)
            task_id = task_manager.add_task('ocr', t, task_no)
            results.append({'task_id': task_no, 'status': 'pending', 'message': '任务已提交，正在处理中', 'task_data': t})
        return ok(f'成功提交 {len(results)} 个OCR任务', {'task': results, 'total': len(results)})
    task_data = task[0] if task else {}
    if not isinstance(task_data, dict):
        return fail('任务数据格式错误，应为字典类型')
    task_no = generate_task_no('ocr')
    if db_initialized:
        try:
            DBWrapper.insert_task(task_no, 1, task_data)
        except Exception as e:
            logger.warning("插入任务记录失败: %s", e)
    video_url = task_data.get('video_url', '')
    if not video_url:
        DBWrapper.update_task_error(task_no, '缺少必要参数: video_url')
        return fail('缺少必要参数: video_url')
    valid, msg = check_file_or_url(video_url)
    if not valid:
        DBWrapper.update_task_error(task_no, msg)
        return fail(msg)
    if db_initialized:
        DBWrapper.update_task_status(task_no, 2)
    task_id = task_manager.add_task('ocr', task_data, task_no)
    return ok('OCR任务已提交到处理队列', {'task_no': task_no, 'task_id': task_id, 'status': 'queued', 'original_file': video_url})

@app.route('/translate', methods=['POST'])
def translate():
    raw = request.get_json(silent=True) or []
    task = raw if isinstance(raw, list) else [raw]
    if len(task) > 1:
        results = []
        for t in task:
            task_no = generate_task_no('translate')
            if not isinstance(t, dict):
                results.append({'task_id': task_no, 'code': 1, 'message': '任务数据格式错误，应为字典类型'})
                continue
            if db_initialized:
                try:
                    DBWrapper.insert_task(task_no, 2, t)
                except Exception as e:
                    logger.warning("插入任务记录失败: %s", e)
            srt_url = t.get('srt_url') or t.get('source_file_url')
            target_language = t.get('target_language', 'English')
            if not srt_url:
                DBWrapper.update_task_error(task_no, '缺少必要参数: srt_url或source_file_url')
                results.append({'task_id': task_no, 'code': 1, 'message': '缺少必要参数: srt_url或source_file_url'})
                continue
            valid, msg = check_file_or_url(srt_url, allowed_extensions=['.srt'])
            if not valid:
                DBWrapper.update_task_error(task_no, msg)
                results.append({'task_id': task_no, 'code': 1, 'message': msg})
                continue
            valid, msg = validate_language(target_language)
            if not valid:
                DBWrapper.update_task_error(task_no, msg)
                results.append({'task_id': task_no, 'code': 1, 'message': msg})
                continue
            if db_initialized:
                DBWrapper.update_task_status(task_no, 2)
            tid = task_manager.add_task('translate', t, task_no)
            results.append({'task_id': task_no, 'code': 0, 'message': '翻译任务已提交到处理队列', 'data': {'status': 'queued', 'original_file': srt_url, 'target_language': target_language}})
        return ok(f'成功提交 {len(results)} 个翻译任务', {'results': results})
    task_data = task[0] if task else {}
    if not isinstance(task_data, dict):
        return fail('任务数据格式错误，应为字典类型')
    task_no = generate_task_no('translate')
    if db_initialized:
        try:
            DBWrapper.insert_task(task_no, 2, task_data)
        except Exception as e:
            logger.warning("插入任务记录失败: %s", e)
    srt_url = task_data.get('srt_url') or task_data.get('source_file_url')
    target_language = task_data.get('target_language', 'English')
    if not srt_url:
        DBWrapper.update_task_error(task_no, '缺少必要参数: srt_url或source_file_url')
        return fail('缺少必要参数: srt_url或source_file_url')
    valid, msg = check_file_or_url(srt_url, allowed_extensions=['.srt'])
    if not valid:
        DBWrapper.update_task_error(task_no, msg)
        return fail(msg)
    valid, msg = validate_language(target_language)
    if not valid:
        DBWrapper.update_task_error(task_no, msg)
        return fail(msg)
    if db_initialized:
        DBWrapper.update_task_status(task_no, 2)
    tid = task_manager.add_task('translate', task_data, task_no)
    return ok('翻译任务已提交到处理队列', {'task_no': task_no, 'task_id': tid, 'status': 'queued', 'original_file': srt_url, 'target_language': target_language})

@app.route('/output-video', methods=['POST'])
def output_video():
    """使用集成了FileManager的完整视频处理功能，返回JSON结果并自动上传到火山云"""
    start_time = time.time()
    try:
        data = request.get_json()
        if not data or 'video_url' not in data:
            return jsonify({'code': 1, 'message': '缺少必要参数: video_url', 'data': {}})
        
        # 生成任务编号并插入数据库记录
        task_no = generate_task_no('output')
        if db_initialized:
            try:
                DBWrapper.insert_task(task_no, 3, data)
            except Exception as e:
                logger.warning("插入任务记录失败: %s", e)
        
        video_url = data['video_url']
        dialog_audio_url = data.get('dialog_audio_url')
        background_music_url = data.get('background_music_url')
        subtitle_url = data.get('subtitle_url')
        output_filename = data.get('output_filename', 'final_video.mp4')
        
        valid, msg = check_file_or_url(video_url, allowed_extensions=['.mp4', '.avi', '.mov'])
        if not valid:
            return jsonify({'code': 1, 'message': msg, 'data': {}})
        
        # 下载输入文件到本地临时目录
        temp_dir = tempfile.mkdtemp()
        try:
            # 下载视频文件
            video_path = os.path.join(temp_dir, 'input_video.mp4')
            ok, local_video = download_file_from_url(video_url, temp_dir)
            if not ok:
                return jsonify({'code': 1, 'message': '下载视频文件失败', 'data': {}})
            video_path = local_video
            
            # 下载对话音频文件（可选）
            dialog_audio_path = None
            if dialog_audio_url:
                ok, local_dialog = download_file_from_url(dialog_audio_url, temp_dir)
                if ok:
                    dialog_audio_path = local_dialog
            
            # 下载背景音乐文件（可选）
            background_music_path = None
            if background_music_url:
                ok, local_bgm = download_file_from_url(background_music_url, temp_dir)
                if ok:
                    background_music_path = local_bgm
            
            # 下载字幕文件（可选）
            subtitle_path = None
            if subtitle_url:
                ok, local_subtitle = download_file_from_url(subtitle_url, temp_dir)
                if ok:
                    subtitle_path = local_subtitle
            
            # 导入和使用集成了FileManager的merge模块
            sys.path.append(os.path.join(os.path.dirname(__file__), 'merge'))
            from add_process_video import merge_video_processing
            
            # 调用完整视频处理功能
            result = merge_video_processing(
                video_path=video_path,
                dialog_audio_path=dialog_audio_path,
                background_music_path=background_music_path,
                subtitle_path=subtitle_path,
                output_path=None,  # 使用默认输出路径
                auto_upload=True   # 自动上传到火山云
            )
            
            if result.get('success'):
                # 如果成功，返回完整的结果，包括火山云URL
                total_time = round(time.time() - start_time, 2)
                result['total_time'] = total_time
                
                # 更新数据库中的任务状态为完成
                if db_initialized:
                    try:
                        DBWrapper.update_task_status(task_no, 4, result)
                    except Exception as e:
                        logger.warning("更新任务状态失败: %s", e)
                
                return jsonify({
                    'code': 0,
                    'message': '视频重制成功（JSON模式）',
                    'data': result
                })
            else:
                # 更新数据库中的任务状态为失败
                if db_initialized:
                    try:
                        DBWrapper.update_task_status(task_no, 5, result)
                    except Exception as e:
                        logger.warning("更新任务状态失败: %s", e)
                
                return jsonify({
                    'code': 1,
                    'message': f"视频重制失败: {result.get('error_message', '未知错误')}",
                    'data': result
                })
        
        finally:
            # 清理临时下载的文件
            try:
                shutil.rmtree(temp_dir)
            except Exception as e:
                logger.warning(f"清理临时文件失败: {e}")
    
    except Exception as e:
        logger.error(f"output-video接口错误: {str(e)}")
        return jsonify({'code': 1, 'message': f'服务器内部错误: {str(e)}', 'data': {}})

@app.route('/task-status', methods=['POST'])
def get_task_status(task_id=None):
    if not task_id:
        task_id = request.args.get('task_id') or request.get_json(silent=True, force=True).get('task_id')
    
    if not task_id:
        return fail('缺少必要参数: task_id')
    
    if db_initialized:
        try:
            task_db = DBWrapper.get_task(task_id)
            if task_db:
                # 获取任务管理器中的状态
                manager_status = task_manager.task_status.get(task_id, {'status': 'unknown'})
                return ok('获取任务状态成功', {
                    'task_id': task_id,
                    'task_no': task_id,
                    'db_task': task_db,
                    'manager_status': manager_status,
                    'source': 'mixed'
                })
        except Exception as e:
            logger.warning("数据库查询失败: %s", e)
    
    status_info = task_manager.task_status.get(task_id, {'status': 'unknown'})
    if isinstance(status_info, dict) and 'task_no' in status_info:
        try:
            task_no = status_info['task_no']
            task_db = DBWrapper.get_task(task_no)
            if task_db:
                return ok('获取任务状态成功', {
                    'task_id': task_id,
                    'task_no': task_no,
                    'db_task': task_db,
                    'manager_status': status_info,
                    'source': 'mixed'
                })
        except Exception:
            pass
    
    return ok('获取任务状态成功', {
        'task_id': task_id,
        'task_no': task_id,
        'db_task': None,
        'manager_status': status_info,
        'source': 'manager_only'
    })

@app.route('/upload-file', methods=['POST'])
def upload_file():
    """
    上传文件到火山云并返回访问URL
    """
    try:
        # 检查是否有文件上传
        if 'file' not in request.files:
            return fail('没有文件被上传')
        
        file = request.files['file']
        if file.filename == '':
            return fail('没有选择文件')
        
        # 获取文件类型
        file_type = request.form.get('file_type', '').lower()
        if not file_type:
            return fail('请指定文件类型 (video/audio/srt)')
        
        if file_type not in ['video', 'audio', 'srt']:
            return fail('不支持的文件类型，仅支持: video, audio, srt')
        
        # 创建临时目录
        upload_dir = os.path.join(os.path.dirname(__file__), 'temp_uploads')
        os.makedirs(upload_dir, exist_ok=True)
        
        # 保存文件到本地临时目录
        temp_filename = f"{int(time.time())}_{file.filename}"
        temp_filepath = os.path.join(upload_dir, temp_filename)
        file.save(temp_filepath)
        
        logger.info(f"文件已保存到临时目录: {temp_filepath}")
        
        # 初始化火山云上传服务
        volc_uploader = VolcCloudUpload()
        
        # 根据文件类型调用相应的上传方法
        if file_type == 'video':
            upload_url = volc_uploader.upload_video(temp_filepath)
        elif file_type == 'audio':
            upload_url = volc_uploader.upload_audio(temp_filepath)
        elif file_type == 'srt':
            upload_url = volc_uploader.upload_srt(temp_filepath)
        
        # 清理临时文件
        try:
            os.remove(temp_filepath)
            logger.info(f"临时文件已清理: {temp_filepath}")
        except Exception as e:
            logger.warning(f"清理临时文件失败: {e}")
        
        if upload_url:
            logger.info(f"文件上传成功: {upload_url}")
            return ok('文件上传成功', {
                'url': upload_url,
                'file_name': file.filename,
                'file_type': file_type,
                'size': os.path.getsize(temp_filepath) if os.path.exists(temp_filepath) else 0
            })
        else:
            return fail('文件上传失败', code=2)
            
    except Exception as e:
        logger.exception("文件上传过程中发生异常")
        return fail(f'文件上传失败: {str(e)}', code=2)

@app.route('/upload-multiple', methods=['POST'])
def upload_multiple_files():
    """
    批量上传多个文件到火山云并返回访问URL列表
    """
    try:
        if 'files' not in request.files:
            return fail('没有文件被上传')
        
        files = request.files.getlist('files')
        if not files or len(files) == 0:
            return fail('没有选择文件')
        
        # 获取文件类型
        file_type = request.form.get('file_type', '').lower()
        if not file_type:
            return fail('请指定文件类型 (video/audio/srt)')
        
        if file_type not in ['video', 'audio', 'srt']:
            return fail('不支持的文件类型，仅支持: video, audio, srt')
        
        # 创建临时目录
        upload_dir = os.path.join(os.path.dirname(__file__), 'temp_uploads')
        os.makedirs(upload_dir, exist_ok=True)
        
        uploaded_results = []
        temp_files_to_cleanup = []
        
        # 初始化火山云上传服务
        volc_uploader = VolcCloudUpload()
        
        for file in files:
            if file.filename == '':
                continue
                
            try:
                # 保存文件到本地临时目录
                temp_filename = f"{int(time.time())}_{file.filename}"
                temp_filepath = os.path.join(upload_dir, temp_filename)
                file.save(temp_filepath)
                temp_files_to_cleanup.append(temp_filepath)
                
                logger.info(f"文件已保存到临时目录: {temp_filepath}")
                
                # 根据文件类型调用相应的上传方法
                if file_type == 'video':
                    upload_url = volc_uploader.upload_video(temp_filepath)
                elif file_type == 'audio':
                    upload_url = volc_uploader.upload_audio(temp_filepath)
                elif file_type == 'srt':
                    upload_url = volc_uploader.upload_srt(temp_filepath)
                
                if upload_url:
                    uploaded_results.append({
                        'original_name': file.filename,
                        'url': upload_url,
                        'file_type': file_type,
                        'size': os.path.getsize(temp_filepath) if os.path.exists(temp_filepath) else 0
                    })
                    logger.info(f"文件上传成功: {upload_url}")
                else:
                    uploaded_results.append({
                        'original_name': file.filename,
                        'error': '上传失败',
                        'file_type': file_type
                    })
            except Exception as e:
                logger.exception(f"处理文件 {file.filename} 时发生错误")
                uploaded_results.append({
                    'original_name': file.filename,
                    'error': f'处理失败: {str(e)}',
                    'file_type': file_type
                })
        
        # 清理临时文件
        for temp_file in temp_files_to_cleanup:
            try:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
                    logger.info(f"临时文件已清理: {temp_file}")
            except Exception as e:
                logger.warning(f"清理临时文件失败: {e}")
        
        # 返回结果
        success_count = len([r for r in uploaded_results if 'url' in r])
        fail_count = len(uploaded_results) - success_count
        
        return ok(f'批量上传完成，成功: {success_count}，失败: {fail_count}', {
            'results': uploaded_results,
            'total': len(uploaded_results),
            'success': success_count,
            'failed': fail_count
        })
            
    except Exception as e:
        logger.exception("批量文件上传过程中发生异常")
        return fail(f'批量文件上传失败: {str(e)}', code=2)

def validate_language(language):
    if not language:
        return False, "语言参数不能为空"
    if language not in SUPPORTED_LANGUAGES:
        return False, f"不支持的语言: {language}"
    return True, ""
if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Video Translation API Server')
    parser.add_argument('--port', type=int, default=5000, help='Port to run the server on (default: 5000)')
    args = parser.parse_args()
    
    app.run(host='0.0.0.0', port=args.port, debug=True)
