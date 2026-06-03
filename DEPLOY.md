# Streamlit 公网部署说明

## A. Streamlit Community Cloud 最简单部署步骤

1. 把项目上传到 GitHub。
2. 打开 Streamlit Community Cloud: https://share.streamlit.io/
3. 使用 GitHub 登录。
4. 选择这个项目所在的 repo。
5. 选择要部署的 branch，例如 `main`。
6. 入口文件填写 `app.py`。
7. 如果项目需要 API Key 或 Token，在 Advanced settings 的 Secrets 中填写；本项目的 PushPlus 推送可选使用 `PUSHPLUS_TOKEN`、`PUSHPLUS_CHANNEL`、`PUSHPLUS_OPTION`、`PUSHPLUS_TARGET_EMAIL`。
8. 点击 Deploy。
9. 复制生成的 `https://xxx.streamlit.app` 公网网址发给别人。

说明：Streamlit Community Cloud 会自动安装 `requirements.txt`，不需要手动配置 `8501` 端口。

## B. Render 备用部署步骤

- Build Command:
  ```bash
  pip install -r requirements.txt
  ```
- Start Command:
  ```bash
  streamlit run app.py --server.address 0.0.0.0 --server.port $PORT
  ```
- 环境变量：
  - 如果不使用 PushPlus 推送，可以不填。
  - 如果使用 PushPlus，在 Render 的 Environment 中添加 `PUSHPLUS_TOKEN`。
  - 可选添加 `PUSHPLUS_CHANNEL`、`PUSHPLUS_OPTION`、`PUSHPLUS_TARGET_EMAIL`。

## C. Railway 备用部署步骤

- Start Command:
  ```bash
  streamlit run app.py --server.address 0.0.0.0 --server.port $PORT
  ```
- 环境变量：
  - 如果不使用 PushPlus 推送，可以不填。
  - 如果使用 PushPlus，在 Railway Variables 中添加 `PUSHPLUS_TOKEN`。
  - 可选添加 `PUSHPLUS_CHANNEL`、`PUSHPLUS_OPTION`、`PUSHPLUS_TARGET_EMAIL`。

## 本项目入口

- 推荐入口文件：`app.py`
- 原始仪表盘文件：`realtime_sector_dashboard.py`
