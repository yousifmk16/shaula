"""Tone presets and Arabic style-guide builder."""

from __future__ import annotations

from shaula.models import HonorificsPolicy, ToneName

TONE_PRESETS: dict[ToneName, dict[str, str]] = {
    "literary-authentic": {
        "label_ar": "فصحى أدبية أصيلة",
        "description": (
            "Contemporary literary Arabic rooted in authentic classical syntax "
            "(أسلوب عربي أصيل خالٍ من العرنجية): vivid, fluid, emotionally resonant, "
            "concise verbs, and distinct character dialogue voices without sounding archaic or journalistic."
        ),
        "instructions": (
            "اكتب بفصحى أدبية أصيلةٍ رشيقة، متخلصة من قوالب الترجمة الحرفية والصحفية، "
            "ذات إيقاع سردي حيّ، مع مراعاة تفرد أسلوب كل شخصية في الحوار."
        ),
    },
    "classical-elevated": {
        "label_ar": "فصحى تراثية رفيعة",
        "description": (
            "Elevated classical Arabic prose with richer diction, balanced rhythmic clauses, "
            "and strong adherence to classical idioms and syntax."
        ),
        "instructions": (
            "اكتب بلغةٍ عربيةٍ فصيحةٍ رفيعة ذات جزالةٍ وبيان، تتخيّر الألفاظ الأصيلة "
            "والمسكوكات الفصيحة، مع حفظ وضوح المعنى وتدفّق السرد."
        ),
    },
    "accessible-clean": {
        "label_ar": "فصحى سلسة معاصرة",
        "description": (
            "Clear, fast-paced, approachable Modern Standard Arabic that remains "
            "free of Al-‘Aranjiyyah calques while prioritizing effortless readability."
        ),
        "instructions": (
            "اكتب بفصحى سلسةٍ قريبةٍ من القارئ دون تعقيدٍ أو إغراب، "
            "مع التزامٍ صارمٍ بتجنّب العرنجية والترجمة الحرفية الركيكة."
        ),
    },
}

HONORIFICS_RULES: dict[HonorificsPolicy, str] = {
    "localize": (
        "عرّب اللواحق والألقاب اليابانية تعريباً طبيعياً يلائم السياق ونبرة المتكلم "
        "(مثل: -sama ← سيدي / مولاتي / سموّ، -san ← سيد / آنسة أو الاكتفاء بالاسم مع نبرة احترام، "
        "-kun/-chan/-tan ← صيغة ودّ أو تحبّب أو تصغير لطيف، -dono ← جناب / حضرة أو صيغة احترام فروسية). "
        "لا تكتب اللاحقة اليابانية بحروف عربية إلا عند الضرورة القصوى."
    ),
    "keep": (
        "احتفظ باللواحق اليابانية منقولةً بحروف عربية عند ظهورها في الأصل الياباني "
        "(مثل: -سان، -ساما، -كون، -تشان، -تان، -دونو) مع حفظ اتساقها."
    ),
    "omit": (
        "احذف اللواحق اليابانية تماماً وعبّر عن الفوارق الطبقية والاحترام عبر صيغة المخاطبة "
        "واختيار الأفعال والألفاظ فقط."
    ),
}


def build_style_guide(
    tone: ToneName = "literary-authentic",
    honorifics_policy: HonorificsPolicy = "localize",
    custom_instructions: str = "",
) -> str:
    """Assemble the tone and honorifics section for writer/editor prompts."""
    preset = TONE_PRESETS.get(tone, TONE_PRESETS["literary-authentic"])
    hon_rule = HONORIFICS_RULES.get(honorifics_policy, HONORIFICS_RULES["localize"])

    parts = [
        f"### النبرة المختارة: {preset['label_ar']} ({tone})",
        preset["instructions"],
        "",
        f"### سياسة الألقاب واللواحق ({honorifics_policy}):",
        hon_rule,
    ]
    if custom_instructions.strip():
        parts.extend(["", "### توجيهات إضافية للمشروع:", custom_instructions.strip()])
    return "\n".join(parts)
