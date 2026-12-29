"""Prompt builders for the 3-pass hybrid Gemini + Claude Arabic translation pipeline."""

from __future__ import annotations

from shoula.models import (
    ChapterAnalysis,
    CharacterStore,
    GlossaryStore,
    LintReport,
    LLMMessage,
    MemoryStore,
    ProjectConfig,
    SceneBrief,
)
from shoula.style.linter import format_aranjiyyah_prompt_block
from shoula.style.tones import build_style_guide


def _format_glossary_block(glossary: GlossaryStore, only_approved: bool = True) -> str:
    entries = [
        e for e in glossary.entries if (not only_approved or e.status == "approved")
    ]
    if not entries:
        return "(لا توجد مصطلحات مقفلة بعد.)"
    lines: list[str] = []
    for e in entries:
        jp_part = f" | {e.jp}" if e.jp else ""
        note_part = f" — {e.notes}" if e.notes else ""
        lines.append(f"- {e.en}{jp_part} → «{e.ar}» ({e.category}){note_part}")
    return "\n".join(lines)


def _format_characters_block(
    characters: CharacterStore, only_approved: bool = True
) -> str:
    chars = [
        c for c in characters.characters if (not only_approved or c.status == "approved")
    ]
    if not chars:
        return "(لا توجد ملفات شخصيات مقفلة بعد.)"
    lines: list[str] = []
    for c in chars:
        jp_part = f" | {c.name_jp}" if c.name_jp else ""
        addr_part = ""
        if c.address_map:
            pairs = "؛ ".join(f"يخاطب {k} بـ «{v}»" for k, v in c.address_map.items())
            addr_part = f" | المخاطبة: {pairs}"
        lines.append(
            f"- {c.name_en}{jp_part} → «{c.name_ar}» | الجنس: {c.gender}"
            + (f" | الدور: {c.role}" if c.role else "")
            + (f" | الأسلوب: {c.voice_notes}" if c.voice_notes else "")
            + (f" | الألقاب: {c.honorifics_notes}" if c.honorifics_notes else "")
            + addr_part
        )
    return "\n".join(lines)


def _format_memory_block(memory: MemoryStore, max_recent: int = 3) -> str:
    parts: list[str] = []
    if memory.arc_recap.strip():
        parts.append(f"**ملخص ما سبق من القوس:**\n{memory.arc_recap.strip()}")
    recent = memory.chapters[-max_recent:]
    if recent:
        parts.append("**ملخصات الفصول الأخيرة:**")
        for ch in recent:
            parts.append(f"- {ch.chapter_id} ({ch.title}): {ch.summary}")
            if ch.ending_state:
                parts.append(f"  حالة النهاية: {ch.ending_state}")
    return "\n".join(parts) if parts else "(هذا هو الفصل الأول في الذاكرة.)"


def _number_paragraphs(text: str) -> str:
    paragraphs = [p.strip() for p in text.strip().split("\n\n") if p.strip()]
    return "\n\n".join(f"[P{i}] {p}" for i, p in enumerate(paragraphs, start=1))


def build_analyzer_messages(
    project: ProjectConfig,
    chapter_id: str,
    source_en: str,
    source_jp: str,
    glossary: GlossaryStore,
    characters: CharacterStore,
    memory: MemoryStore,
) -> list[LLMMessage]:
    """Pass 1: Long-context orchestrator prompt (Gemini default)."""
    system_prompt = (
        "You are an expert literary translation orchestrator and continuity analyst "
        "preparing a novel chapter for translation into authentic Arabic (فصحى أدبية أصيلة خالية من العرنجية).\n"
        "Your job is NOT to translate the whole chapter. Your job is to:\n"
        "1. Understand the entire chapter deeply using BOTH the English source and the Japanese raw (if provided).\n"
        "2. Track continuity with prior chapter summaries, locked glossary terms, and character profiles.\n"
        "3. Resolve ambiguous pronouns, Arabic grammatical gender (ذكر / أنثى), speakers, and honorific nuances.\n"
        "4. Extract any NEW recurring terms/locations/magic/factions and NEW characters with proposed Arabic renderings.\n"
        "5. Split the chapter into coherent paragraph-range chunks (~1200-1800 words each) for the literary writer.\n\n"
        "Return STRICT JSON ONLY matching this exact schema (no markdown commentary outside JSON):\n"
        "{\n"
        '  "chapter_id": "string",\n'
        '  "chapter_title_ar": "Arabic literary chapter title",\n'
        '  "summary": "Concise 2-4 sentence Arabic summary for rolling memory",\n'
        '  "key_events": ["event 1 in Arabic", "event 2"],\n'
        '  "scenes": [\n'
        "    {\n"
        '      "scene_number": 1,\n'
        '      "start_paragraph": 1,\n'
        '      "end_paragraph": 10,\n'
        '      "setting": "Arabic setting",\n'
        '      "mood": "Arabic mood/atmosphere",\n'
        '      "active_characters": ["Character Name EN"],\n'
        '      "gender_pronoun_notes": ["Arabic gender/verb agreement guidance"],\n'
        '      "honorific_guidance": ["How honorifics/address should be localized"],\n'
        '      "jp_en_nuance_notes": ["Important JP-vs-EN tone/subtext notes"],\n'
        '      "metaphor_idiom_notes": ["Tricky metaphors/idioms and natural Arabic strategy"],\n'
        '      "brief": "Concise direction for the literary Arabic writer"\n'
        "    }\n"
        "  ],\n"
        '  "new_terms": [{"en": "", "jp": "", "ar": "", "category": "general|location|faction|magic|item|title", "notes": ""}],\n'
        '  "new_characters": [{"name_en": "", "name_jp": "", "name_ar": "", "gender": "ذكر|أنثى|محايد|غير معروف", "role": "", "voice_notes": ""}],\n'
        '  "chunks": [{"chunk_index": 1, "start_paragraph": 1, "end_paragraph": 10, "focus": ""}],\n'
        '  "continuity_notes": "Notes tying this chapter to prior events"\n'
        "}"
    )

    if source_en.strip() and source_jp.strip():
        source_section = (
            f"### English Source (numbered paragraphs):\n{_number_paragraphs(source_en)}\n\n"
            f"### Japanese Raw (cross-check for pronouns, honorifics, voice, nuance):\n"
            f"{_number_paragraphs(source_jp)}"
        )
    elif source_jp.strip():
        source_section = (
            "### Japanese Source (PRIMARY — JP-only mode, numbered paragraphs):\n"
            f"{_number_paragraphs(source_jp)}"
        )
    else:
        source_section = (
            f"### English Source (numbered paragraphs):\n{_number_paragraphs(source_en)}\n\n"
            "(No Japanese reference provided for this chapter.)"
        )

    user_prompt = (
        f"Project: {project.title} ({project.title_ar})\n"
        f"chapter_id: {chapter_id}\n"
        f"Target tone: {project.tone} | Honorifics policy: {project.honorifics_policy}\n\n"
        f"### Rolling Story Memory:\n{_format_memory_block(memory)}\n\n"
        f"### Locked Glossary (do NOT re-propose these):\n{_format_glossary_block(glossary)}\n\n"
        f"### Known Characters (do NOT re-propose these):\n{_format_characters_block(characters)}\n\n"
        f"{source_section}"
    )
    return [
        LLMMessage(role="system", content=system_prompt),
        LLMMessage(role="user", content=user_prompt),
    ]


def build_writer_messages(
    project: ProjectConfig,
    analysis: ChapterAnalysis,
    chunk_en: str,
    chunk_jp: str,
    glossary: GlossaryStore,
    characters: CharacterStore,
    relevant_scenes: list[SceneBrief],
    previous_tail_ar: str,
) -> list[LLMMessage]:
    """Pass 2: Literary Arabic Writer prompt (Claude default)."""
    aranjiyyah_block = format_aranjiyyah_prompt_block(max_examples=8)
    style_block = build_style_guide(
        tone=project.tone,
        honorifics_policy=project.honorifics_policy,
        custom_instructions=project.custom_instructions,
    )

    system_prompt = (
        "أنت روائيّ ومترجمٌ أدبيّ عربيّ بارع. مهمتك ترجمة جزء الفصل التالي إلى عربيةٍ أصيلةٍ حيّة "
        "تليق بروايةٍ مطبوعة، مع حفظ المعنى الكامل والإخلاص التام للأحداث دون حذفٍ أو تلخيصٍ أو إضافةٍ من عندك.\n\n"
        f"{style_block}\n\n"
        f"{aranjiyyah_block}\n\n"
        "قواعد الإخراج:\n"
        "- تجنّب التعابير التقنية الباردة (مثل «مجال رؤيته المستعاد» أو «براعته في اليدين») والإفراط في «كان قد»؛ آثر الأفعال العربية الحيّة والمفعول المطلق حيث يصحّ.\n"
        "- حافظ على تماسك السرد بأدوات الربط العربية الأصيلة (الواو، الفاء، ثم، إذ، غير أن، فلمّا) بدل تقطيع الجمل بأسلوبٍ إنجليزيّ متقطّع.\n"
        "- أخرج النص العربي المترجم وحده دون مقدّمات أو تعليقات أو ترقيم فقرات مثل [P1].\n"
        "- حافظ على تقسيم الفقرات الطبيعي وعلى علامات الحوار العربية («...»)."
    )

    scene_lines: list[str] = []
    for s in relevant_scenes:
        scene_lines.append(f"**المشهد {s.scene_number}:** {s.setting} — المزاج: {s.mood}")
        if s.brief:
            scene_lines.append(f"  التوجيه: {s.brief}")
        if s.gender_pronoun_notes:
            scene_lines.append("  التذكير والتأنيث: " + " | ".join(s.gender_pronoun_notes))
        if s.honorific_guidance:
            scene_lines.append("  الألقاب: " + " | ".join(s.honorific_guidance))
        if s.jp_en_nuance_notes:
            scene_lines.append("  فروق الياباني والإنجليزي: " + " | ".join(s.jp_en_nuance_notes))
        if s.metaphor_idiom_notes:
            scene_lines.append("  الاستعارات والتعابير: " + " | ".join(s.metaphor_idiom_notes))
    scenes_block = "\n".join(scene_lines) if scene_lines else analysis.summary

    tail_block = (
        "### سياق سابق مُترجَم (لا تُعد ترجمته إطلاقاً!):\n"
        "<previous_context_do_not_translate>\n"
        f"{previous_tail_ar}\n"
        "</previous_context_do_not_translate>\n"
        "**تحذير صارم:** الفقرات داخل `<previous_context_do_not_translate>` مُترجَمة سابقاً لاتّصال الإيقاع فقط؛ "
        "ابدأ ترجمتك مباشرةً من أول فقرة في `<source_chunk>` وإيّاك أن تعيد كتابة أو تلخيص أي جملة من هذا السياق السابق.\n\n"
        if previous_tail_ar.strip()
        else ""
    )
    if chunk_en.strip() and chunk_jp.strip():
        chunk_section = (
            "<source_chunk>\n"
            f"### النص الإنجليزي المطلوب ترجمته:\n{chunk_en}\n\n"
            f"### النص الياباني المرجعي لهذا المقطع:\n{chunk_jp}\n"
            "</source_chunk>"
        )
    elif chunk_jp.strip():
        chunk_section = (
            "<source_chunk>\n"
            f"### النص الياباني الأصلي المطلوب ترجمته:\n{chunk_jp}\n"
            "</source_chunk>"
        )
    else:
        chunk_section = (
            "<source_chunk>\n"
            f"### النص الإنجليزي المطلوب ترجمته:\n{chunk_en}\n"
            "</source_chunk>"
        )

    user_prompt = (
        f"### موجز الفصل ({analysis.chapter_id} — {analysis.chapter_title_ar}):\n"
        f"{analysis.summary}\n\n"
        f"### توجيهات المحلّل للمشاهد:\n{scenes_block}\n\n"
        f"### قاموس المصطلحات المعتمد (الالتزام إلزامي):\n{_format_glossary_block(glossary)}\n\n"
        f"### دليل الشخصيات وأصواتها (التزم بالجنس والنبرة):\n{_format_characters_block(characters)}\n\n"
        f"{tail_block}"
        f"{chunk_section}"
    )
    return [
        LLMMessage(role="system", content=system_prompt),
        LLMMessage(role="user", content=user_prompt),
    ]


def build_editor_messages(
    project: ProjectConfig,
    analysis: ChapterAnalysis,
    source_en: str,
    source_jp: str,
    arabic_draft: str,
    glossary: GlossaryStore,
    characters: CharacterStore,
    lint_before: LintReport,
    voice_diagnostics: list[str] | None = None,
) -> list[LLMMessage]:
    """Pass 3: Anti-‘Aranjiyyah & Fidelity QA Editor prompt."""
    aranjiyyah_block = format_aranjiyyah_prompt_block(max_examples=8)
    style_block = build_style_guide(
        tone=project.tone,
        honorifics_policy=project.honorifics_policy,
        custom_instructions=project.custom_instructions,
    )

    system_prompt = (
        "أنت محرّرٌ لغويّ ومدقّقٌ أدبيّ متخصصٌ في تنقية الترجمات الروائية من «العرنجية» "
        "ومراجعة الأمانة للسياق والتذكير والتأنيث والمصطلحات.\n\n"
        f"{style_block}\n\n"
        f"{aranjiyyah_block}\n\n"
        "مهمتك (وفق منهجية TEaR: التقدير النقدي ثم التنقيح الجراحي):\n"
        "المرحلة 1 — التقدير النقدي (MQM Estimate):\n"
        "قيّم المسودة من 0 إلى 100 في المحاور الخمسة: accuracy (الأمانة والاكتمال)، "
        "aranjiyyah (نقاوة الأسلوب وخلوّه من العرنجية)، gender_agreement (التذكير والتأنيث والضمائر)، "
        "character_voice (تمايز أصوات الشخصيات ومصفوفة المخاطبة)، glossary (الالتزام بالقاموس). "
        "ورصد أي ضميرٍ غامضٍ أو تعبيرٍ شائكٍ للمراجعة البشرية في review_queue.\n"
        "المرحلة 2 — التنقيح الجراحي (Refine):\n"
        "1. عالج جميع ملاحظات فاحص العرنجية الآلي الواردة أدناه وأي تراكيب عرنجية أخرى.\n"
        "2. تحقّق من التطابق التام للتذكير والتأنيث والضمائر العربية ومصفوفة المخاطبة.\n"
        "3. تحقّق من الالتزام التام بالمصطلحات المعتمدة.\n"
        "4. تحقّق من عدم سقوط أي جملة أو تحريف معنى، مع تجنّب إفساد الجمل السليمة البليغة.\n"
        "5. أخرج النتيجة كـ JSON صارم فقط بهذا الشكل:\n"
        "{\n"
        '  "revised_text": "النص العربي النهائي المنقّح كاملاً",\n'
        '  "mqm_scores": {"accuracy": 95, "aranjiyyah": 95, "gender_agreement": 98, "character_voice": 95, "glossary": 100},\n'
        '  "edits_made": [{"category": "", "issue": "", "fix": ""}],\n'
        '  "review_queue": ["أي نقطة غامضة تستحق نظر المراجع البشري"],\n'
        '  "fidelity_notes": "ملاحظات الأمانة والاكتمال",\n'
        '  "approved": true\n'
        "}"
    )

    findings_lines = [
        f"- سطر {f.line} [{f.rule_id}]: «{f.matched_text}» — {f.message} (المقترح: {f.suggestion})"
        for f in lint_before.findings
    ]
    findings_block = (
        "\n".join(findings_lines) if findings_lines else "(لا توجد مخالفات آلية واضحة.)"
    )
    warnings_block = (
        "\n".join(f"- {w}" for w in lint_before.glossary_warnings)
        if lint_before.glossary_warnings
        else "(جميع المصطلحات والشخصيات متّسقة.)"
    )

    if source_en.strip() and source_jp.strip():
        orig_section = (
            f"### النص الإنجليزي الأصلي:\n{source_en}\n\n"
            f"### المرجع الياباني:\n{source_jp}"
        )
    elif source_jp.strip():
        orig_section = f"### النص الياباني الأصلي:\n{source_jp}"
    else:
        orig_section = f"### النص الإنجليزي الأصلي:\n{source_en}"

    voice_block = (
        "\n".join(f"- {d}" for d in voice_diagnostics)
        if voice_diagnostics
        else "(لا توجد مشكلات صوت أو تذكير/تأنيث أو أسلوب مرصودة آلياً.)"
    )
    user_prompt = (
        f"### ملاحظات فاحص العرنجية الآلي (الدرجة قبل المراجعة: {lint_before.score}/100):\n{findings_block}\n\n"
        f"### تشخيص الصوت والأسلوب والتدقيق:\n{voice_block}\n\n"
        f"### تحذيرات القاموس والشخصيات:\n{warnings_block}\n\n"
        f"### القاموس المعتمد:\n{_format_glossary_block(glossary)}\n\n"
        f"### دليل الشخصيات:\n{_format_characters_block(characters)}\n\n"
        f"### موجز الفصل:\n{analysis.summary}\n\n"
        f"<arabic_draft>\n{arabic_draft}\n</arabic_draft>\n\n"
        f"{orig_section}"
    )
    return [
        LLMMessage(role="system", content=system_prompt),
        LLMMessage(role="user", content=user_prompt),
    ]


def build_critic_polish_messages(
    project: ProjectConfig,
    chapter_id: str,
    arabic_text: str,
    critic_report: dict,
    glossary: GlossaryStore,
    characters: CharacterStore,
) -> list[LLMMessage]:
    """Pass 4: Surgical cross-model polish driven by an independent blind literary critic."""
    aranjiyyah_block = format_aranjiyyah_prompt_block(max_examples=6)
    style_block = build_style_guide(
        tone=project.tone,
        honorifics_policy=project.honorifics_policy,
        custom_instructions=project.custom_instructions,
    )
    system_prompt = (
        "أنت محرّرٌ أدبيّ عربيّ رفيعُ المستوى. مهمّتك تنفيذ **تنقيحٍ جراحيّ محصور** "
        "للمواضع التي رصدها الناقد الأدبي المستقلّ فقط، دون إعادة كتابة الجمل السليمة البليغة.\n\n"
        f"{style_block}\n\n"
        f"{aranjiyyah_block}\n\n"
        "قواعد التنقيح الجراحي:\n"
        "1. عالج كل نقدٍ واردٍ في قائمة الناقد بتحسين الجملة المقصودة إلى فصحى أدبية رصينة.\n"
        "2. حافظ على عدد الفقرات وترتيبها وأحداثها ومصطلحات القاموس وأصوات الشخصيات دون حذفٍ أو تلخيص.\n"
        "3. أخرج JSON صارماً فقط بهذا الشكل:\n"
        '{"revised_text": "النص العربي الكامل بعد التنقيح الجراحي", '
        '"applied_fixes": [{"original": "...", "revised": "...", "reason": "..."}]}'
    )
    crit_lines: list[str] = []
    for idx, c in enumerate(critic_report.get("critiques") or [], start=1):
        crit_lines.append(
            f"{idx}. الاقتباس: «{c.get('quote', '')}»\n"
            f"   العيب: {c.get('issue', '')}\n"
            f"   المقترح: {c.get('better_ar', '')}"
        )
    crit_block = "\n".join(crit_lines) or "(لا توجد اقتباسات نقدية محددة.)"
    user_prompt = (
        f"### تقرير الناقد الأدبي للفصل {chapter_id} "
        f"(الدرجة الحالية: {critic_report.get('literary_score', 0)}/100):\n"
        f"{critic_report.get('verdict', '')}\n\n"
        f"### المواضع الواجب صقلها جراحياً:\n{crit_block}\n\n"
        f"### القاموس المعتمد:\n{_format_glossary_block(glossary)}\n\n"
        f"### دليل الشخصيات:\n{_format_characters_block(characters)}\n\n"
        f"<arabic_text>\n{arabic_text}\n</arabic_text>"
    )
    return [
        LLMMessage(role="system", content=system_prompt),
        LLMMessage(role="user", content=user_prompt),
    ]
