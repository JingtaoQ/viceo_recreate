# coding:utf-8
from __future__ import print_function

import json
import os
import hashlib
import random
import string
import sys
import argparse
from volcengine.util.Functions import Function
from volcengine.vod.VodService import VodService
from volcengine.vod.models.request.request_vod_pb2 import VodUploadMediaRequest
from dotenv import load_dotenv

class VolcCloudUpload:
    def __init__(self):
        dotenv_path = os.path.join(os.path.dirname(__file__),'..' '.env')
        load_dotenv(dotenv_path)
        self.ak = os.getenv('VOLC_CLOUD_AK')
        self.sk = os.getenv('VOLC_CLOUD_SK')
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
        """
        if not os.path.exists(file_path):
            print(f"文件不存在: {file_path}")
            return None
            
        file_extension = os.path.splitext(file_path)[1].lower()
        if file_extension not in ['.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv']:
            print(f"不支持的视频格式: {file_extension}")
            return None
            
        if file_name is None:
            base_name = os.path.splitext(os.path.basename(file_path))[0]
            file_name = self._generate_random_name(base_name + file_extension)
        
        upload_path = f"{self.video_dir}/{file_name}"
        
        print(f"开始上传视频: {file_path}")
        print(f"目标目录: {self.video_dir}")
        print(f"上传路径: {upload_path}")
        
        try:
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
            
            print("正在上传...")
            resp = self.vod_service.upload_media(req)
            
            if resp.ResponseMetadata.Error.Code == '':
                data = resp.Result.Data
                print("上传成功!")
                
                video_url = f"https://media-videocdn.juhaokanya.com/video-process/video/{file_name}"
                print(f"视频访问URL: {video_url}")
                return video_url
            else:
                print(f"上传失败: {resp.ResponseMetadata.Error}")
                print(f"请求ID: {resp.ResponseMetadata.RequestId}")
                return None
                
        except Exception as e:
            print(f"上传过程中发生错误: {str(e)}")
            return None
    
    def upload_srt(self, file_path, file_name=None):
        """
        上传SRT字幕文件到火山云并返回访问URL
        """
        if not os.path.exists(file_path):
            print(f"文件不存在: {file_path}")
            return None
            
        file_extension = os.path.splitext(file_path)[1].lower()
        if file_extension != '.srt':
            print(f"不支持的字幕格式: {file_extension}，只支持.srt格式")
            return None
            
        if file_name is None:
            base_name = os.path.splitext(os.path.basename(file_path))[0]
            file_name = self._generate_random_name(base_name + file_extension)
        
        upload_path = f"{self.srt_dir}/{file_name}"
        
        print(f"开始上传字幕: {file_path}")
        print(f"目标目录: {self.srt_dir}")
        print(f"上传路径: {upload_path}")
        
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
            
            print("正在上传...")
            resp = self.vod_service.upload_media(req)
            
            if resp.ResponseMetadata.Error.Code == '':
                data = resp.Result.Data
                print("上传成功!")
                
                srt_url = f"https://media-videocdn.juhaokanya.com/video-process/srt/{file_name}"
                print(f"字幕访问URL: {srt_url}")
                return srt_url
            else:
                print(f"上传失败: {resp.ResponseMetadata.Error}")
                print(f"请求ID: {resp.ResponseMetadata.RequestId}")
                return None
                
        except Exception as e:
            print(f"上传过程中发生错误: {str(e)}")
            return None

    def upload_audio(self, file_path, file_name=None):
        if not os.path.exists(file_path):
            print(f"文件不存在: {file_path}")
            return None
            
        file_extension = os.path.splitext(file_path)[1].lower()
        if file_extension not in ['.mp3', '.wav', '.aac', '.flac']:
            print(f"不支持的音频格式: {file_extension}")
            return None
            
        if file_name is None:
            original_name = os.path.basename(file_path)
            file_name = self._generate_random_name(original_name)
            
        upload_path = f"{self.audio_dir}/{file_name}"
        
        print(f"开始上传音频: {file_path}")
        print(f"上传路径: {upload_path}")
        
        try:
            req = VodUploadMediaRequest()
            req.SpaceName = self.space_name
            req.FilePath = file_path
            req.FileName = upload_path
            req.FileExtension = file_extension
            req.CallbackArgs = ''
            req.StorageClass = 1
            req.UploadHostPrefer = ''
            
            get_meta_function = Function.get_meta_func()
            req.Functions = json.dumps([get_meta_function])
            
            print("正在上传...")
            resp = self.vod_service.upload_media(req)
            
            if resp.ResponseMetadata.Error.Code == '':
                data = resp.Result.Data
                print("上传成功!")
                
                audio_url = f"https://media-videocdn.juhaokanya.com/video-process/audio/{file_name}"
                print(f"音频访问URL: {audio_url}")
                return audio_url
            else:
                print(f"上传失败: {resp.ResponseMetadata.Error}")
                print(f"请求ID: {resp.ResponseMetadata.RequestId}")
                return None
                
        except Exception as e:
            print(f"上传过程中发生错误: {str(e)}")
            return None


def main():
    parser = argparse.ArgumentParser(description='上传视频、音频或字幕文件到火山云')
    parser.add_argument('file_path', nargs='?', default='/Users/netjoy/Desktop/短剧1105/1109/video/5.mp4', 
                       help='要上传的文件路径（视频、音频或字幕文件）')
    parser.add_argument('--type', choices=['video', 'audio', 'srt'], default='video',
                       help='文件类型：video（视频）、audio（音频）、srt（字幕），默认为video')
    
    args = parser.parse_args()
    
    uploader = VolcCloudUpload()
    file_path = args.file_path
    
    if not os.path.exists(file_path):
        print(f"文件不存在: {file_path}")
        return
    
    if args.type == 'video':
        video_url = uploader.upload_video(file_path)
        if video_url:
            print(f"视频上传成功，访问地址: {video_url}")
        else:
            print("视频上传失败")
    elif args.type == 'audio':
        audio_url = uploader.upload_audio(file_path)
        if audio_url:
            print(f"音频上传成功，访问地址: {audio_url}")
        else:
            print("音频上传失败")
    elif args.type == 'srt':
        srt_url = uploader.upload_srt(file_path)
        if srt_url:
            print(f"SRT字幕上传成功，访问地址: {srt_url}")
        else:
            print("SRT字幕上传失败")

if __name__ == '__main__':
    main()