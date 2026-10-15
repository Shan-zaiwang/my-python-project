# Python Calculator CI

提供加法和乘法函数，以及覆盖四个指定示例的 pytest 测试。

本地运行：

```bash
python -m pip install -r requirements.txt
pytest -v
```

每次 push 或 pull request 都会触发 GitHub Actions，在 Ubuntu 和 Python 3.11 环境中运行测试。工作流仅授予仓库内容读取权限。
