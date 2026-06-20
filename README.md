# 酒吧记账系统 - 后端 API

Flask 后端服务，为微信小程序提供记账 API。

## 本地开发

```bash
pip install -r requirements.txt
python app.py
```

## 生产部署（Render）

1. 将代码推送到 GitHub
2. 在 Render Dashboard 中点击 "New Blueprint"
3. 连接你的 GitHub 仓库
4. Render 会自动读取 render.yaml 并部署
5. 部署完成后在 Render Dashboard 查看 HTTPS 域名

## 环境变量

- `DATABASE_URL`: PostgreSQL 连接串（生产环境）
- `PORT`: 服务端口（Render 自动设置）
- `SECRET_KEY`: Flask 密钥（生产环境自动生成）
