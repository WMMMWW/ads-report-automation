# 广告日报与店铺订单自动化

当前 Django 项目用于腾讯广告日报、京准通/聚好麦订单核对、巨量引擎日报和抖音商城订单文件解析。**本仓库代码与配置说明代表当前版本**；旧的 `D:\自动做表代码\cord` 是历史脚本，只用于理解旧流程，不应把旧店铺清单或表格结构覆盖到本项目。

## 启动

```powershell
py -m pip install -r requirements.txt
py -m playwright install chromium
py manage.py migrate
py manage.py runserver 127.0.0.1:8010
```

打开 `http://127.0.0.1:8010/`。运行配置、账号和浏览器登录态按 [HANDOFF.md](HANDOFF.md) 在本机恢复；常用按钮说明见 [OPERATIONS.md](OPERATIONS.md)。

旧入口 `py playwright_group_c_test.py` 仍是 `collect_login_states --keep-open` 的兼容包装；新操作建议直接用 `py manage.py collect_login_states --keep-open`。

## 当前页面

- `/reports/tencent-ads/`：腾讯日报、CID 商品、荣发 JDS/财务、新曲线日报。
- `/reports/oceanengine/`：巨量引擎日报。
- `/reports/douyin-mall-files/`：抖音商城导出订单文件与验证码桥接。
- `/reports/douyin-mall-parser/`：按商品 ID 解析店铺订单、预览并写入飞书。
- `/config/report-tags/`：管理腾讯日报标签与指标。

## 安全边界

`.env`、飞书应用密钥与 OAuth token、浏览器登录态、数据库、导出压缩包/表格、调试截图和日志均为本机运行数据，不纳入 Git。不要把这些文件改名后提交。交接需要的网页登录凭据按用户要求列在私有仓库的交接文档中；如果仓库可见范围改变，应先移除凭据并轮换密码。
