# Web 宿主生产部署

本页说明 **runtime + Web 宿主** 在公网或内网非回环地址上监听时的配置。完整生态边界见 [landscape.md](../landscape.md)。

## 监听地址纪律

- `--host` 必须是**具体** IPv4/IPv6 地址，禁止 `0.0.0.0` / `::`（与上游 webserver 一致）。
- 绑定**非回环**地址时，必须设置 **`MINIHARNESS_WEB_TOKEN`**（或等效 owner 鉴权），否则进程在启动时退出。

优先级：`--host` / `--port` → 环境变量 `MINIHARNESS_WEB_HOST` / `MINIHARNESS_WEB_PORT` → 缺省 `127.0.0.1` 与端口 `0`（由操作系统分配）。

## 反向代理后的公开 URL

远程浏览器登录（`remoteConnection`）需要面向用户的 **可达 URL**，而不是进程绑定的内网地址。

| 方式 | 说明 |
|---|---|
| CLI | `--public-url https://agent.example.com/` |
| 环境变量 | `MINIHARNESS_WEB_PUBLIC_URL` |

公开 URL 的主机名须出现在 **受信主机** 列表中（见下一节），且须配置 **Web token**，`remoteConnection/loginUrl` 才会变为 `available`。

## 受信主机

防止将远程登录绑定到未声明的域名。

| 方式 | 说明 |
|---|---|
| CLI | `--trusted-host agent.example.com`（可重复）；支持 `*.suffix.example` |
| 环境变量 | `MINIHARNESS_WEB_TRUSTED_HOSTS`（逗号分隔） |

未配置任何受信主机时，行为与历史版本一致：只要公开 URL 非回环且已配置 token，即视为可远程登录。生产环境建议**显式**列出域名。

## TLS 终止

在应用进程内直接 HTTPS（常见于内网证书或小规模部署）：

| 方式 | 说明 |
|---|---|
| CLI | `--tls-cert /path/fullchain.pem --tls-key /path/privkey.pem` |
| 环境变量 | `MINIHARNESS_WEB_TLS_CERT` / `MINIHARNESS_WEB_TLS_KEY` |

证书与私钥须**成对**提供，路径在启动时校验。更大规模部署也可在反向代理终止 TLS，进程侧仍监听 HTTP，公开 URL 使用 `https://`。

## 示例

内网进程绑定固定地址，反代对外：

```sh
export MINIHARNESS_WEB_TOKEN='…'
miniharness --profile web \
  --host 192.168.1.10 --port 8080 \
  --public-url https://agent.corp.example/ \
  --trusted-host agent.corp.example
```

进程内 TLS：

```sh
export MINIHARNESS_WEB_TOKEN='…'
miniharness --profile web \
  --host 192.168.1.10 --port 8443 \
  --public-url https://192.168.1.10:8443/ \
  --trusted-host 192.168.1.10 \
  --tls-cert ./cert.pem --tls-key ./key.pem
```

## 相关文档

- OTLP 遥测出站（与宿主 TLS 独立）：[telemetry-egress.md](telemetry-egress.md)
- Wire 与 Remote 方法：[interface-wire.md](../interface-wire.md)
- `webui/` 构建与静态承载：仓库根 [README.zh.md](https://github.com/ZKeepCurious/mini-deepseek-harness-python/blob/main/README.zh.md)（「Web UI」节）与教程 [07-web-surface.md](../chapters/07-web-surface.md)