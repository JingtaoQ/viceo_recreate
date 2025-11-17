import pymysql
import logging
import json

logger = logging.getLogger(__name__)

db_config = {
    'host': '10.0.10.106',
    'user': 'root',
    'password': 'Netjoy@123',
    'database': 'video_translate',
    'port': 3306,
    'charset': 'utf8mb4'
}

def init_db():
    """初始化数据库连接"""
    try:
        connection = pymysql.connect(**db_config)
        cursor = connection.cursor()
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS task (
                no VARCHAR(255) PRIMARY KEY,
                type VARCHAR(100) NOT NULL,
                request TEXT,
                status INT DEFAULT 1 COMMENT '1=pending, 2=running, 3=completed, 4=finished, 5=failed',
                response TEXT,
                result_url VARCHAR(500),
                start_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                end_at TIMESTAMP NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='任务表';
        """)
        
        # 创建索引
        cursor.execute("SELECT COUNT(*) FROM information_schema.statistics WHERE table_schema = %s AND table_name = 'task' AND index_name = 'idx_no'", (db_config['database'],))
        if cursor.fetchone()[0] == 0:
            cursor.execute("CREATE INDEX idx_no ON task(no)")
            
        cursor.execute("SELECT COUNT(*) FROM information_schema.statistics WHERE table_schema = %s AND table_name = 'task' AND index_name = 'idx_status'", (db_config['database'],))
        if cursor.fetchone()[0] == 0:
            cursor.execute("CREATE INDEX idx_status ON task(status)")
        
        connection.commit()
        cursor.close()
        connection.close()
        
        logger.info("数据库初始化成功")
        return True
    except pymysql.MySQLError as e:
        logger.error(f"数据库初始化失败: {e}")
        return False

def get_db():
    """获取数据库连接"""
    try:
        connection = pymysql.connect(**db_config)
        return connection
    except pymysql.MySQLError as e:
        logger.error(f"数据库连接失败: {e}")
        return None

def close_db(connection):
    """关闭数据库连接"""
    try:
        if connection:
            connection.close()
            logger.debug("数据库连接已关闭")
    except Exception as e:
        logger.error(f"关闭数据库连接失败: {e}")

def insert_task(task_no, task_type, request_data, response_data=None, status=1):
    """插入任务记录"""
    try:
        connection = pymysql.connect(**db_config)
        cursor = connection.cursor()
        
        cursor.execute("""
            INSERT INTO task (no, type, request, status, response) 
            VALUES (%s, %s, %s, %s, %s)
        """, (task_no, task_type, json.dumps(request_data), status, json.dumps(response_data)))
        
        connection.commit()
        cursor.close()
        connection.close()
        
        logger.info(f"插入任务记录成功: {task_no}")
        return True
    except pymysql.MySQLError as e:
        logger.error(f"插入任务记录失败: {e}")
        return False

def update_task_status(task_id, status, output_data=None, error_message=None, progress=None):
    """更新task表中的任务状态"""
    try:
        connection = get_db()
        if not connection:
            return False
            
        cursor = connection.cursor()
        
        if isinstance(status, str):
            # 1.排队中 2.进行中 3.成功 4.失败
            status_map = {'pending': 1, 'running': 2, 'completed': 3, 'failed': 4}
            status = status_map.get(status.lower(), int(status) if status.isdigit() else 1)
        else:
            status = int(status)
        
        update_fields = ["status = %s"]
        values = [status, task_id]
        
        if error_message is not None:
            update_fields.append("response = %s")
            values.insert(-1, json.dumps({"error": error_message}))
        elif output_data is not None:
            if isinstance(output_data, dict):
                update_fields.append("response = %s")
                values.insert(-1, json.dumps(output_data))
            else:
                update_fields.append("response = %s")
                values.insert(-1, output_data)
        
        # 如果状态是最终状态（finished/failed），设置end_at时间
        if status in [4, 5]:  # 4=finished, 5=failed
            update_fields.append("end_at = NOW()")
        
        sql = f"UPDATE task SET {', '.join(update_fields)} WHERE no = %s"
        cursor.execute(sql, values)
        
        connection.commit()
        cursor.close()
        close_db(connection)
        logger.info(f"任务状态更新成功: {task_id} -> {status}")
        return True
    except Exception as e:
        logger.error(f"更新任务状态失败: {e}")
        return False

def get_task_status(task_id):
    """获取任务状态（查询task表）"""
    task_info = get_task(task_id)
    return task_info

def get_task(task_id):
    """获取任务信息（查询task表）"""
    try:
        connection = get_db()
        if not connection:
            return None
            
        cursor = connection.cursor(pymysql.cursors.DictCursor)
        cursor.execute("""
            SELECT no as task_id, type as task_type, status, request as input_data,
                   response as output_data, result_url, start_at, end_at, 
                   created_at, updated_at
            FROM task WHERE no = %s
        """, (task_id,))
        
        result = cursor.fetchone()
        if result:
            # 处理JSON字段
            if result.get('input_data') and isinstance(result['input_data'], str):
                try:
                    import json
                    result['input_data'] = json.loads(result['input_data'])
                except:
                    pass
            
            if result.get('output_data') and isinstance(result['output_data'], str):
                try:
                    import json
                    result['output_data'] = json.loads(result['output_data'])
                except:
                    pass
        
        cursor.close()
        close_db(connection)
        
        return result
    except Exception as e:
        logger.error(f"获取任务信息失败: {e}")
        return None

def get_task_status(task_id):
    """获取任务状态（查询task表）"""
    task_info = get_task(task_id)
    return task_info

# 测试数据库连接
try:
    connection = pymysql.connect(**db_config)
    cursor = connection.cursor()
    cursor.execute("SELECT 1")
    cursor.close()
    connection.close()
    print("数据库连接成功")
except pymysql.MySQLError as e:
    print(f"数据库连接失败: {e}")