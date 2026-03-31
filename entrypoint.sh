#!/bin/sh
set -e

CONFIG_PATH="/app/config.yaml"

if [ -n "$LLM_API_KEY" ]; then
    echo "使用环境变量生成 config.yaml ..."
    cat > "$CONFIG_PATH" <<EOF
adapter: ${LLM_ADAPTER:-default}
base_url: "${LLM_BASE_URL}"
model: "${LLM_MODEL}"
api_key: "${LLM_API_KEY}"
context_window: ${LLM_CONTEXT_WINDOW:-128000}
EOF

    # 可选：修复模型
    if [ -n "${FIX_MODEL:-}" ]; then
        cat >> "$CONFIG_PATH" <<EOF

fix_model:
  adapter: ${FIX_ADAPTER:-${LLM_ADAPTER:-default}}
  base_url: "${FIX_BASE_URL:-${LLM_BASE_URL}}"
  model: "${FIX_MODEL}"
  api_key: "${FIX_API_KEY:-${LLM_API_KEY}}"
EOF
    fi

    # 可选：诊断模型
    if [ -n "${DIAGNOSE_MODEL:-}" ]; then
        cat >> "$CONFIG_PATH" <<EOF

diagnose_model:
  adapter: ${DIAGNOSE_ADAPTER:-${LLM_ADAPTER:-default}}
  base_url: "${DIAGNOSE_BASE_URL:-${LLM_BASE_URL}}"
  model: "${DIAGNOSE_MODEL}"
  api_key: "${DIAGNOSE_API_KEY:-${LLM_API_KEY}}"
EOF
    fi

    echo "config.yaml 已生成。"
elif [ -f "$CONFIG_PATH" ]; then
    echo "使用挂载的 config.yaml ..."
else
    echo "错误：未找到 LLM 配置。请设置 LLM_API_KEY 环境变量或挂载 config.yaml。" >&2
    exit 1
fi

exec "$@"
