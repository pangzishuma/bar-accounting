"""
Gunicorn WSGI entry point for production deployment on Render.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 导入 app, db, seed_default_data
from app import app, db, seed_default_data

# 初始化数据库（表已存在则跳过）
with app.app_context():
    db.create_all()
    seed_default_data()

# 导出 app 供 Gunicorn 调用
app = app

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5001))
    app.run(host='0.0.0.0', port=port)
