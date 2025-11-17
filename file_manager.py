#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
统一文件管理模块
负责管理所有生成文件的保存路径，并自动上传到火山云并返回URL
"""

import os
import json
from pathlib import Path
from typing import Dict, List, Optional
from datetime import datetime

from .volaccloud import VolcCloudUpload

class FileManager:
    def __init__(self, base_dir: str = None):
        """初始化文件管理器"""
        if base_dir is None:
            base_dir = Path.cwd()
        
        self.base_dir = Path(base_dir)
        self.volc_uploader = VolcCloudUpload()
        
        self.directories = {
            'video': self.base_dir / 'video-process' / 'video',
            'audio': self.base_dir / 'video-process' / 'audio', 
            'subtitle': self.base_dir / 'video-process' / 'srt',
            'temp': self.base_dir / 'temp',
            'logs': self.base_dir / 'logs',
            'intermediate': self.base_dir / 'video-process' / 'intermediate'
        }
        
        self._create_directories()
    
    def _create_directories(self):
        for name, path in self.directories.items():
            path.mkdir(parents=True, exist_ok=True)
    
    def get_video_path(self, filename: str, create_subdir: str = None) -> str:
        if create_subdir:
            video_path = self.directories['video'] / create_subdir
            video_path.mkdir(exist_ok=True)
            return str(video_path / filename)
        return str(self.directories['video'] / filename)
    
    def get_audio_path(self, filename: str, create_subdir: str = None) -> str:
        if create_subdir:
            audio_path = self.directories['audio'] / create_subdir
            audio_path.mkdir(exist_ok=True)
            return str(audio_path / filename)
        return str(self.directories['audio'] / filename)
    
    def get_subtitle_path(self, filename: str, create_subdir: str = None) -> str:
        if create_subdir:
            subtitle_path = self.directories['subtitle'] / create_subdir
            subtitle_path.mkdir(exist_ok=True)
            return str(subtitle_path / filename)
        return str(self.directories['subtitle'] / filename)
    
    def get_temp_path(self, filename: str) -> str:
        return str(self.directories['temp'] / filename)
    
    def get_intermediate_path(self, filename: str) -> str:
        return str(self.directories['intermediate'] / filename)
    
    def get_final_video_path(self, filename: str) -> str:
        return str(self.directories['video'] / filename)
    
    def upload_to_volc_and_get_url(self, file_path: str, file_type: str = 'video') -> Optional[str]:
        if not os.path.exists(file_path):
            print(f"文件不存在，无法上传: {file_path}")
            return None
        
        try:
            if file_type == 'video':
                return self.volc_uploader.upload_video(file_path)
            elif file_type == 'audio':
                return self.volc_uploader.upload_audio(file_path)
            elif file_type == 'subtitle':
                return self.volc_uploader.upload_srt(file_path)
            else:
                print(f"不支持的文件类型: {file_type}")
                return None
        except Exception as e:
            print(f"上传文件到火山云失败: {e}")
            return None
    
    def upload_multiple_files(self, file_paths: Dict[str, str]) -> Dict[str, str]:
        url_mapping = {}
        
        for file_key, (file_path, file_type) in file_paths.items():
            url = self.upload_to_volc_and_get_url(file_path, file_type)
            if url:
                url_mapping[file_key] = url
            else:
                url_mapping[file_key] = None
        
        return url_mapping
    
    def create_process_result(self, 
                            success: bool,
                            input_file: str = None,
                            output_files: Dict[str, str] = None,
                            file_types: Dict[str, str] = None,
                            error_message: str = None,
                            processing_time: float = None,
                            auto_upload: bool = True) -> Dict:
        result = {
            "success": success,
            "timestamp": datetime.now().isoformat(),
            "processing_time": processing_time
        }
        
        if input_file:
            result["input_file"] = str(input_file)
        
        if output_files:
            result["output_files"] = output_files
            
            if auto_upload:
                file_paths_mapping = {}
                file_types_mapping = file_types or {}
                
                for file_key, file_path in output_files.items():
                    if os.path.exists(file_path):
                        if file_types_mapping.get(file_key):
                            file_type = file_types_mapping[file_key]
                        else:
                            ext = Path(file_path).suffix.lower()
                            if ext in ['.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv']:
                                file_type = 'video'
                            elif ext in ['.mp3', '.wav', '.aac', '.flac']:
                                file_type = 'audio'
                            elif ext in ['.srt']:
                                file_type = 'subtitle'
                            else:
                                file_type = 'video'  
                        
                        file_paths_mapping[file_key] = (file_path, file_type)
                
                if file_paths_mapping:
                    urls = self.upload_multiple_files(file_paths_mapping)
                    result["urls"] = urls
                    print(f"批量上传完成，共上传 {len([v for v in urls.values() if v])} 个文件")
            
        if error_message:
            result["error_message"] = error_message
        
        return result
    
    def get_all_paths(self) -> Dict[str, str]:
        """获取所有管理目录的路径"""
        return {name: str(path) for name, path in self.directories.items()}
    
    def cleanup_temp_files(self, temp_files: List[str] = None):
        """清理临时文件"""
        if temp_files is None:
            # 清理临时目录中的所有文件
            temp_dir = self.directories['temp']
            if temp_dir.exists():
                for file_path in temp_dir.iterdir():
                    try:
                        if file_path.is_file():
                            file_path.unlink()
                    except Exception as e:
                        print(f"清理临时文件失败 {file_path}: {e}")
        else:
            # 清理指定的临时文件
            for temp_file in temp_files:
                try:
                    if os.path.exists(temp_file):
                        os.remove(temp_file)
                except Exception as e:
                    print(f"清理临时文件失败 {temp_file}: {e}")

# 全局文件管理器实例
file_manager = FileManager()

def get_file_manager() -> FileManager:
    """获取全局文件管理器实例"""
    return file_manager