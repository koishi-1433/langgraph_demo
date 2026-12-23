"""
mcp_server/tools/validate_content.py
旅游攻略内容质量校验工具（基于 travel://standards）。
"""
import re
from typing import Any

from mcp_server.instance import mcp
from config.logging import get_logger

logger = get_logger(__name__)


@mcp.tool()
def validate_travel_content(content: str) -> dict[str, Any]:
    """验证旅游攻略内容质量 - 基于 travel://standards

    Args:
        content: 生成的攻略内容

    Returns:
        验证结果，包含评分、问题列表、改进建议
    """
    try:
        logger.info(f"[MCP工具] 验证攻略内容，长度: {len(content)}")
        validations = []
        score = 100

        checks = {
            "has_title": ("有标题", "# " in content),
            "has_attractions": ("有景点章节", "景点" in content or "🎯" in content),
            "has_attraction_tips": ("有景点避坑", "避坑" in content),
            "has_foods": ("有美食章节", "美食" in content or "🍜" in content),
            "has_hotels": ("有住宿章节", "住宿" in content or "🏨" in content),
            "has_weather": ("有时间/气候章节", "时间" in content or "季节" in content or "🌤️" in content),
            "has_tips": ("有实用贴士", "贴士" in content or "💡" in content),
            "has_itinerary": ("有行程路线", "路线" in content or "Day" in content or "📅" in content),
            "has_disclaimer": ("有免责声明", "免责声明" in content or "仅供参考" in content),
        }

        for name, (desc, passed) in checks.items():
            validations.append({"item": desc, "passed": passed, "deduct": 0 if passed else 10})
            if not passed:
                score -= 10

        # P1-9：删除恒真的 no_fake_info（"禁止编造" not in content 几乎总为真），
        # 改为可验证的「伪造/占位痕迹检测」并加硬门槛，杜绝 90 字短文拿 95 分。
        placeholder_markers = (
            "Check 12306", "信息待补充", "4-6 hours", "300-600 CNY",
            "08:00 → 14:00", "车次: 暂无", "时间: --:-- → --:--",
        )
        section_count = len(re.findall(r"^#{1,6}\s", content, re.M))
        quality_checks = {
            "price_year": ("价格标注年份", any(year in content for year in ["2025", "2026", "年参考"])),
            "no_placeholder": ("无占位/伪造数据", not any(m in content for m in placeholder_markers)),
            "has_sources": (
                "有可核查来源",
                ("http://" in content or "https://" in content)
                and ("参考来源" in content or "来源" in content),
            ),
            "has_sections": ("章节结构完整（≥5 个标题）", section_count >= 5),
            "length_ok": ("内容长度充足（>800 字）", len(content) > 800),
            "emoji_usage": ("使用emoji", any(e in content for e in ["🎯", "🍜", "🏨", "🌤️", "💡", "📅"])),
        }

        for name, (desc, passed) in quality_checks.items():
            validations.append({"item": desc, "passed": passed, "deduct": 0 if passed else 5})
            if not passed:
                score -= 5

        score = max(0, score)
        # 长度与章节是硬门槛：短文即使凑齐关键词也不得判为通过
        hard_gates = {
            "length_ok": len(content) > 800,
            "has_sections": section_count >= 5,
            # 检出伪造/占位痕迹时一票否决，不允许靠凑关键词通过
            "no_placeholder": not any(m in content for m in placeholder_markers),
        }
        passed = score >= 70 and all(hard_gates.values())

        return {
            "score": score,
            "passed": passed,
            "validations": validations,
            "content_length": len(content),
            "section_count": section_count,
            "hard_gates": hard_gates,
            "suggestions": [] if passed else [v["item"] for v in validations if not v["passed"]],
            "standards_reference": "travel://standards"
        }

    except Exception as e:
        logger.error(f"[MCP工具] 验证失败: {str(e)}")
        return {"score": 0, "passed": False, "error": str(e), "suggestions": ["验证过程出错，建议人工检查"]}
