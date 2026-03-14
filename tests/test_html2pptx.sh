#!/usr/bin/env bash
# ----------------------------------------------------------
# test_html2pptx.sh — 将指定 slides 目录下的 HTML 批量转换为 PPTX
#
# 用法:
#   ./tests/test_html2pptx.sh <slides_dir> [output.pptx] [layout]
#
# 示例:
#   ./tests/test_html2pptx.sh output/test_0313_output2/slides
#   ./tests/test_html2pptx.sh output/test_0313_output2/slides result.pptx
#   ./tests/test_html2pptx.sh output/test_0313_output2/slides result.pptx 4:3
# ----------------------------------------------------------

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
HTML2PPTX_DIR="$PROJECT_ROOT/html2pptx"
CLI_SCRIPT="$HTML2PPTX_DIR/html2pptx_cli.js"

# ---------- 参数解析 ----------
SLIDES_DIR="${1:-}"
if [[ -z "$SLIDES_DIR" ]]; then
  echo "用法: $0 <slides_dir> [output.pptx] [layout]"
  echo ""
  echo "  slides_dir   包含 HTML 幻灯片的目录"
  echo "  output.pptx  输出文件路径 (默认: <slides_dir>/../output.pptx)"
  echo "  layout       版式: 16:9 | 4:3 | A1-A4 | auto (默认: 16:9)"
  exit 1
fi

# 转为绝对路径
SLIDES_DIR="$(cd "$SLIDES_DIR" && pwd)"

if [[ ! -d "$SLIDES_DIR" ]]; then
  echo "错误: 目录不存在: $SLIDES_DIR"
  exit 1
fi

HTML_COUNT=$(find "$SLIDES_DIR" -maxdepth 1 -name '*.html' | wc -l | tr -d ' ')
if [[ "$HTML_COUNT" -eq 0 ]]; then
  echo "错误: $SLIDES_DIR 下没有找到 HTML 文件"
  exit 1
fi

OUTPUT_PPTX="${2:-$(dirname "$SLIDES_DIR")/output.pptx}"
LAYOUT="${3:-16:9}"

# ---------- NODE_PATH 检测 ----------
NODE_PATH=""
for candidate in "$HTML2PPTX_DIR/node_modules" "$HOME/.cache/deeppresenter/html2pptx/node_modules"; do
  if [[ -d "$candidate/pptxgenjs" ]]; then
    NODE_PATH="$candidate"
    break
  fi
done

if [[ -z "$NODE_PATH" ]]; then
  echo "错误: 找不到 node_modules (pptxgenjs)，请先在 html2pptx/ 下执行 npm install"
  exit 1
fi

# ---------- 执行转换 ----------
echo "========================================"
echo " html2pptx 批量转换测试"
echo "========================================"
echo "输入目录:  $SLIDES_DIR"
echo "HTML 数量: $HTML_COUNT"
echo "输出文件:  $OUTPUT_PPTX"
echo "版式:      $LAYOUT"
echo "----------------------------------------"

START_TIME=$(date +%s)

NODE_PATH="$NODE_PATH" node "$CLI_SCRIPT" \
  --html_dir "$SLIDES_DIR" \
  --output "$OUTPUT_PPTX" \
  --layout "$LAYOUT" \
  --soft

END_TIME=$(date +%s)
ELAPSED=$((END_TIME - START_TIME))

# ---------- 结果验证 ----------
if [[ -f "$OUTPUT_PPTX" ]]; then
  FILE_SIZE=$(ls -lh "$OUTPUT_PPTX" | awk '{print $5}')
  echo "----------------------------------------"
  echo "转换成功!"
  echo "输出文件:  $OUTPUT_PPTX"
  echo "文件大小:  $FILE_SIZE"
  echo "耗时:      ${ELAPSED}s"
  echo "========================================"
else
  echo "----------------------------------------"
  echo "转换失败: 输出文件未生成"
  echo "========================================"
  exit 1
fi
