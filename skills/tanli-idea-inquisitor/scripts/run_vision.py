#!/usr/bin/env python3
"""手动评测：从本地 docx 提取首张图片并验证宿主模型视觉输入（导入无副作用）。"""
from __future__ import annotations

import argparse
import base64
from pathlib import Path

import manual_common as mc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docx", type=Path, default=mc.DEFAULT_VISION_DOCX, help="本地 docx 文件路径")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true", help="只检查本地文件是否存在，不提取图片、不调 API")
    args = parser.parse_args(argv)
    try:
        system_prompt = mc.load_prompts("system-prompt.md")
        if not args.docx.is_file():
            raise FileNotFoundError(f"缺少本地 docx：{args.docx}（请放入 local-data/ 或传 --docx）")
        if args.dry_run:
            print(f"[DRY-RUN OK] vision: docx_bytes={args.docx.stat().st_size}，未提取/上传图片、未调用 API")
            return 0
        try:
            from docx import Document
        except ImportError as exc:
            raise RuntimeError("缺少 python-docx；请在技能隔离 venv 中安装 requirements.txt") from exc
        doc = Document(str(args.docx))
        image_parts = [rel.target_part for rel in doc.part.rels.values() if "image" in rel.reltype]
        if not image_parts:
            print("文档中未发现图片，未调用 API。")
            return 0
        first = image_parts[0]
        b64 = base64.b64encode(first.blob).decode("ascii")
        ext = first.content_type.split("/")[-1] if hasattr(first, "content_type") else "png"
        client, model = mc.make_client_and_model()
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": [
                    {"type": "text", "text": "请描述这张学术图表的内容，包括坐标轴、图例、数据趋势等。如果无法识别图像，请说明。"},
                    {"type": "image_url", "image_url": {"url": f"data:image/{ext};base64,{b64}"}},
                ]},
            ],
            temperature=0.3,
            max_tokens=1000,
        )
        output = response.choices[0].message.content or ""
    except (FileNotFoundError, RuntimeError) as exc:
        parser.error(str(exc))
        return 2
    out = mc.write_output(mc.resolve_output(args.output, "vision_output.md"), output)
    print(f"已保存视觉测试输出：{out}（{len(output)} 字符）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
