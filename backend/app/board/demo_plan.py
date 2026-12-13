"""Sprint 2 stand-in for the Project Manager: every prompt becomes the same task tree.

Sprint 3 replaces this with `proje-muduru` producing the plan (plan.decompose).
"""

from app.schemas.task import TaskSpec

DEMO_PLAN_VERSION = "sprint2-demo"


def demo_plan(prompt: str) -> list[TaskSpec]:
    def t(key: str, title: str, capability: str, deps: list[str], sections: list[str]) -> TaskSpec:
        return TaskSpec.model_validate(
            {
                "key": key,
                "title": title,
                "capability": capability,
                "depends_on": deps,
                "output_sections": sections,
                "input": {"prompt": prompt, "plan": DEMO_PLAN_VERSION},
            }
        )

    return [
        t("plan", "Talebi incele ve işi planla", "plan.decompose", [], ["open_questions"]),
        t("oku", "Proje dosyalarını oku", "project.read", ["plan"], ["meta", "process"]),
        t("bom", "Malzeme listesini (BOM) çıkar", "bom.extract", ["oku"], ["bom"]),
        t("arastir", "Eksik datasheet'leri araştır", "research.component", ["bom"], ["notes"]),
        t("fiyat", "BOM'u fiyatlandır, teklif hazırla", "pricing.quote", ["bom", "arastir"],
          ["quote"]),
        t("io", "I/O listesini çıkar", "io.extract", ["oku"], ["io_list", "devices"]),
        t("plc_tasarim", "PLC yazılımını tasarla", "plc.design", ["io"], ["plc_ir"]),
        t("plc_uret", "PLC kodunu üret", "plc.generate", ["plc_tasarim"], []),
        t("hmi", "HMI ekranlarını tasarla", "hmi.design", ["plc_uret"], ["hmi_ir"]),
        t("gozden", "Sonuçları gözden geçir, özet çıkar", "plan.review", ["fiyat", "hmi"], []),
    ]  # fmt: skip
