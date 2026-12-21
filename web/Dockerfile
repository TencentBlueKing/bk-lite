FROM node:24.22.1-alpine AS builder

ARG NEXUS_NODEJS_REPOSITY

WORKDIR /app

# 设置Node.js最大堆内存为4GB
ENV NODE_OPTIONS="--max-old-space-size=8192"
ENV PNPM_HOME="/pnpm"

# 跳过 electron 二进制下载（react-devtools 的传递依赖，构建期不需要）
ENV ELECTRON_SKIP_BINARY_DOWNLOAD=1

# 如果提供了 NEXUS_NODEJS_REPOSITY，则切换 npm 源
RUN if [ -n "$NEXUS_NODEJS_REPOSITY" ]; then \
  echo "Setting npm registry to: $NEXUS_NODEJS_REPOSITY"; \
  npm config set registry "$NEXUS_NODEJS_REPOSITY"; \
  else \
  echo "Using default npm registry"; \
  fi

RUN corepack enable && corepack prepare pnpm@11.20.0 --activate
RUN pnpm config set store-dir /pnpm/store

# 如果提供了 NEXUS_NODEJS_REPOSITY，则切换 pnpm 源。
# pnpm 11 会校验 lockfile tarball 主机与当前 registry 是否一致；CI 用 Nexus、
# 本地常用 npmmirror，必须信任已提交 lockfile，integrity 仍会校验。
RUN if [ -n "$NEXUS_NODEJS_REPOSITY" ]; then \
  echo "Setting pnpm registry to: $NEXUS_NODEJS_REPOSITY"; \
  pnpm config set registry "$NEXUS_NODEJS_REPOSITY"; \
  pnpm config set trust-lockfile true; \
  else \
  echo "Using default pnpm registry"; \
  fi

ADD . .

RUN echo 'NEXTAPI_URL="http://bklite-server:8000"' > .env.local

RUN pnpm install --frozen-lockfile
RUN pnpm run build

FROM node:24.22.1-alpine
ENV COREPACK_HOME="/usr/local/share/corepack"
RUN corepack enable && corepack prepare pnpm@11.20.0 --activate && chmod -R a+rX "$COREPACK_HOME"

# 在生产环境也设置内存限制
ENV NODE_OPTIONS="--max-old-space-size=2048"
ENV HOME="/home/node"

WORKDIR /app
COPY --from=builder /app/.next ./.next
COPY --from=builder /app/public ./public
COPY --from=builder /app/node_modules ./node_modules
COPY --from=builder /app/package.json ./
# pnpm 11 在 run script 前校验依赖状态；必须带上声明 verifyDepsBeforeRun: false
# 的 pnpm-workspace.yaml 与 lockfile，否则运行期触发交互式重装直接崩溃
COPY --from=builder /app/pnpm-workspace.yaml /app/pnpm-lock.yaml ./

# 仅开放运行期必需的缓存与 HOME 目录给非 root 账号，构建产物与依赖保持 root 只读
RUN mkdir -p /app/.next/cache /home/node && \
    chown -R node:node /app/.next/cache /home/node && \
    chmod 0755 /app/.next/cache /home/node

USER node

CMD ["pnpm", "run", "start"]
# 或者直接写明端口（如需更显式可改为：CMD ["pnpm", "exec", "next", "start", "-p", "3001"]）
