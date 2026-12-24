"""Single source for discoverable delivered and planned operations."""

from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from typing import Any

from imagen_cli import i18n
from imagen_cli.application.gpu import GPU_CHOICES
from imagen_cli.domain.contracts import CreationInput, InvocationEvent, Result
from imagen_cli.providers import vocabulary

from .options import OPTION_METADATA


@dataclass(frozen=True)
class Command:
    name: str
    summary: str
    milestone: str = "M1"
    available: bool = False
    summary_en: str = ""


COMMANDS = {
    command.name: command
    for command in (
        Command("help", "查看命令帮助；--agent 返回安全调用手册", available=True),
        Command("schema", "离线查看输入、输出、默认值和交付状态", available=True),
        *(
            Command(name, "尚未交付；不会上传或创建请求")
            for name in (
                "profile add",
                "profile list",
                "profile show",
                "profile update",
                "job cancel",
            )
        ),
        *(
            Command(name, summary, available=True)
            for name, summary in (
                (
                    "generate",
                    "直接生成，带图则编辑；--dry-run 预览，--plan-only 待批准，--async 入队",
                ),
                ("edit", "按输入顺序直接编辑；--dry-run 预览，--plan-only 待批准，--async 入队"),
                ("vibe plan", "离线准备 Vibe 编码计划；可能单独收费，金额未知"),
                ("vibe execute", "凭精确摘要执行一次 Vibe 编码；不自动重试"),
                ("vibe status", "查看 Vibe 准备状态；不发送请求"),
                ("plan show", "查看持久执行计划；不发送请求"),
                ("plan approve", "显式批准计划摘要；不发送请求"),
                ("plan execute", "执行已批准计划；最多发送一次供应商创建请求"),
                ("plan retry", "按原计划重建一次新请求，生成新的待批准计划"),
                ("providers", "查询本地 profile 的供应商；不联网探测"),
                ("models", "查询本地声明的模型与修订；不联网探测"),
                ("profile add", "新增本地 profile；只保存 credential_ref"),
                ("profile list", "列出本地 profile"),
                ("profile show", "查看本地 profile"),
                ("profile update", "创建新的 profile revision"),
                ("profile set", "以命令行参数创建或更新 profile；接受 env:/keyring:/private: 引用"),
                ("profile secret", "把 --key-file 的密钥写入私有存储并更新 credential_ref；不回显"),
                ("session create", "创建本地创作会话"),
                ("session list", "分页列出本地会话"),
                ("session show", "查看本地会话历史"),
                ("session resume", "恢复本地会话快照；不发送请求"),
                ("session fork", "从指定 turn 与产物分支新会话；不发送请求"),
                ("session export", "导出不含秘密的可移植 ZIP；不发送请求"),
                ("session import", "校验 ZIP 并事务导入，重映射全部标识"),
                ("session import-image", "把本地图片或视频导入会话并生成新产物；不覆盖原文件"),
                ("session delete", "逻辑删除 session；需显式 --yes"),
                ("session remove-artifact", "从会话中移除指定的产物图片"),
                ("session remove-image", "从会话中移除指定的产物图片（同 remove-artifact）"),
                ("job get", "查看持久任务事实"),
                ("job wait", "有界等待本地任务状态；不轮询供应商"),
                ("job fetch", "从本地持久响应补存内联图片或安全下载结果；不重新生成"),
                ("job reconcile", "核对本地 staging 并恢复图片；不重新生成"),
                ("job cancel", "wait 停止观察；local 校验执行者身份后请求终止；remote 未开放"),
                ("worker status", "查看持久 worker 与启动身份；不派发创建"),
                ("worker start", "在支持的平台启动隔离 worker，执行 async 队列并维持心跳"),
                ("worker recover", "仅接管过期租约做观察/恢复；不重发创建"),
                ("batch submit", "用 --yes 确认批量执行；先离线校验，子请求会话必须各不相同"),
                ("batch get", "查看批次汇总与全部子任务事实；不改变子任务"),
                ("batch wait", "有界等待批次汇总；不重试子任务"),
                ("asset gc", "dry-run 列出未被引用的受管产物；--plan --yes 仅确认该清单"),
                ("asset show", "查看单个产物的路径、归属与来源事实"),
                ("asset delete", "永久删除指定产物实体并清理本地文件"),
                ("asset remove", "永久删除指定产物实体（同 asset delete）"),
                ("asset open", "用系统默认程序打开产物图片，或 --folder 打开所在目录"),
                ("asset save", "把产物另存到指定路径；不覆盖已有文件"),
                ("cache audit", "列出可回收空间与字节数；不删除"),
                ("cache purge", "凭清单摘要确认后回收；默认 dry-run"),
                ("skills", "交互式技能管理：选择操作、范围、agent 和技能"),
                ("skills list", "列出可安装的 agent skill"),
                ("skills install", "把 agent skill 安装到当前项目或全局"),
                ("skills update", "把已安装的 agent skill 更新到当前版本"),
                ("skills uninstall", "卸载 Imagen 管理的 agent skill"),
                ("update", "检查是否有新版本；只读网络请求，不安装"),
                ("models refresh", "从 profile 端点拉取模型列表；只写 provider_models"),
                ("models add", "手工声明一个模型，evidence=manual"),
                ("models use", "把一个模型设为 profile 默认；未声明时按 manual 登记"),
                ("models list", "列出 profile 的已声明模型"),
                ("image export", "本地图片与动图导出：格式转换、压缩、缩放、透明度映射和批处理"),
                ("image batch", "对本机目录批量执行算子、预设或流水线，校验已完成输出后续跑"),
                ("video export", "本地视频转码、压缩、缩放、截取和 GIF 导出"),
                ("transform", "应用确定性变换，生成新文件或产物；文件默认不入库，且不覆盖源文件"),
                ("compare", "计算两个产物的 PSNR 与 SSIM；只读，不创建新产物"),
                ("sheet", "把本机文件或库内图片拼成联系表，另存到本机或会话库"),
                ("ops", "列出可用的确定性变换操作"),
                ("superres run", "本地或远程恢复或超分；本地文件默认不入库，超预算先确认"),
                ("superres models", "列出超分模型、许可、下载与安装状态"),
                ("superres doctor", "用一个 32×32 图跑一 tile，证明请求的 backend 真的生效"),
                ("superres install", "装运行时与所选模型；不给 --model 只装运行时；需 --accept"),
                ("superres fetch", "按固定摘要下载超分权重；需 --accept"),
                ("superres benchmark", "用降采样自洽比较多个超分模型的 PSNR/SSIM 与耗时"),
                ("matting run", "选择本地、API 或远端抠图；远端须指定 worker，文件默认不入库"),
                ("matting models", "列出抠图模型、许可、下载与安装状态"),
                ("matting doctor", "用 64×64 图跑一次推理，证明请求的 backend 真的生效"),
                ("matting install", "装运行时与所选抠图模型；需 --accept"),
                ("matting fetch", "按固定摘要下载抠图权重；需 --accept"),
                ("watermark identify", "只读检查 C2PA/EXIF/XMP/IPTC/TC260 与可见、不可见标记"),
                ("watermark metadata", "复制产物并移除 AI 元数据；--remove 才写入新产物"),
                ("watermark visible", "复制产物并移除已注册的可见 AI 标记"),
                ("watermark erase", "按 --region 擦除指定矩形区域并复制产物；不覆盖原图"),
                ("watermark all", "依次移除可见、不可见与元数据水印并生成新产物；需许可证确认"),
                ("watermark classify", "只读按像素分类来源或拍摄属性；不是来源证明"),
                ("watermark batch", "按目录处理图片并写入新目录；不覆盖源目录；支持四种模式"),
                ("watermark video identify", "只读检查视频容器中的 AI 元数据与稳定可见标记"),
                ("watermark video metadata", "复制视频并移除 AI 元数据；--remove 才写入新产物"),
                ("watermark video visible", "复制视频并移除已注册的可见标记；无匹配时不写产物"),
                ("watermark video all", "复制视频并依次移除可见标记与 AI 元数据；可选像素重建"),
                ("watermark video invisible", "用共享噪声场重建视频像素以破坏 SynthID 类水印"),
                ("watermark video batch", "按目录处理视频并写入新目录；不覆盖源目录"),
                ("watermark invisible", "用扩散重建移除不可见水印；需 GPU；超内存预算先确认"),
                ("watermark resample", "降采样后用超分重建像素；只破坏像素统计，不证明水印已移除"),
                ("watermark synthid", "生成来源核验报告，记录人工核验结果；不上传、不自动检测"),
                ("watermark status", "报告隔离 raiw 环境、版本、能力与内存上限；不打印密钥"),
                ("watermark setup", "预览或创建隔离 raiw 环境；需 --accept 才安装"),
                ("watermark update", "新建并验证隔离 raiw 环境后切换；失败保留旧环境；需 --accept"),
                ("remote add", "登记远程 GPU 端点；探测 /v1/meta 后写入 config.json"),
                ("remote colab", "登记已登录的现有 Colab 会话；须预装同版本 worker"),
                ("remote list", "列出已登记的远程端点；不打印凭据"),
                ("remote status", "读取端点状态并刷新登记的 GPU 与 worker digest"),
                ("remote inspect", "离线查看端点归属、未结束任务和关闭方式"),
                ("remote remove", "移除一个远程端点登记"),
                ("remote jobs list", "列出本地记录的远程 job；可按 provider 过滤"),
                ("remote job get", "读取远程 job 的本地记录与实时状态"),
                ("remote job resume", "重新读取 queued/running/succeeded job 并取回结果"),
                ("remote job retry-interrupted", "仅对 interrupted job 以同一 digest 重新入队"),
                ("remote job cancel", "尽力取消远程 job；结果如实记录"),
                ("deploy status", "只读检查 Salad/Modal worker 的镜像、就绪与登记漂移"),
                ("deploy update", "更新 worker 需 --accept，Salad 改名并删除旧组另需 --yes"),
                ("deploy build", "显式构建 worker 或 Salad 队列镜像；需 --accept"),
                ("deploy remove", "删除 Salad 容器组或停止 Modal 应用；需 --accept --yes"),
                ("deploy secret set", "把部署密钥写入私有存储并只返回 private: 引用"),
                ("language", "查看或设置默认界面语言"),
                ("tui", "打开终端控制面板；只读浏览与确认式删除"),
            )
        ),
    )
}


_SUMMARY_EN = {
    "vibe plan": "Plan Vibe encoding offline; possible separate charge, amount unknown",
    "vibe execute": "Execute exact approved Vibe digest once; never retries automatically",
    "vibe status": "Observe persisted Vibe preparation; sends no request",
    "help": "Show command help; --agent returns the safe-call manual",
    "schema": "Inspect input, output, defaults and delivery status offline",
    "generate": "Generate now or edit attached images; --dry-run previews, --plan-only requests "
    "approval, --async queues",
    "edit": "Edit images now; --dry-run previews, --plan-only requests approval, --async queues",
    "plan show": "Show a persisted execution plan; sends no request",
    "plan approve": "Approve a plan digest explicitly; sends no request",
    "plan execute": "Execute an approved plan; sends at most one provider creation request",
    "plan retry": "Rebuild one new request from the original plan as a new plan awaiting approval",
    "providers": "Show providers for local profiles; no network probe",
    "models": "Show locally declared models and revisions; no network probe",
    "profile add": "Add a local profile; stores only credential_ref",
    "profile list": "List local profiles",
    "profile show": "Show a local profile",
    "profile update": "Create a new profile revision",
    "profile set": "Create or update a profile from CLI arguments; accepts "
    "env:/keyring:/private: references",
    "profile secret": "Store the --key-file secret in private storage and update "
    "credential_ref; never echoes it",
    "session create": "Create a local creation session",
    "session list": "List local sessions with pagination",
    "session show": "Show local session history",
    "session resume": "Restore a local session snapshot; sends no request",
    "session fork": "Branch a new session from a turn and artifact; sends no request",
    "session export": "Export a portable ZIP without secrets; sends no request",
    "session import": "Validate a ZIP and import it transactionally with remapped identities",
    "session import-image": "Import a local image into a session as a new artifact; "
    "never overwrites the source file",
    "session delete": "Soft-delete a session; requires explicit --yes",
    "session remove-artifact": "Remove the given artifact image from a session",
    "session remove-image": "Remove the given artifact image from a session "
    "(same as remove-artifact)",
    "job get": "Show persisted job facts",
    "job wait": "Wait for local job state with a bound; does not poll the provider",
    "job fetch": "Save inline images or safely download results from a persisted response; "
    "does not regenerate",
    "job reconcile": "Reconcile local staging and restore images; does not regenerate",
    "job cancel": "wait stops observing; local verifies the executor identity before "
    "requesting termination; remote is not available",
    "worker status": "Show the persisted worker and launch identity; dispatches no creation",
    "worker start": "Start an isolated worker on supported platforms to run the async queue "
    "and keep a heartbeat",
    "worker recover": "Take over expired leases for observation/recovery only; "
    "never resends creation",
    "batch submit": "Confirm with --yes; validate all children in distinct sessions before sending",
    "batch get": "Show the batch summary and every child job's facts; does not change children",
    "batch wait": "Wait for the batch summary with a bound; does not retry children",
    "asset gc": "Dry-run lists unreferenced managed artifacts; --plan --yes confirms only "
    "that list",
    "asset show": "Show one artifact's path, ownership and provenance facts",
    "asset delete": "Permanently delete the given artifact and clean up local files",
    "asset remove": "Permanently delete the given artifact (same as asset delete)",
    "asset open": "Open the artifact with the system default application, or its folder "
    "with --folder",
    "asset save": "Save the artifact to a chosen path; never replaces an existing file",
    "cache audit": "List reclaimable entries and bytes; deletes nothing",
    "cache purge": "Reclaim after confirming the inventory digest; dry-run by default",
    "skills": "Interactive skill manager: choose action, scope, agents and skills",
    "skills list": "List installable agent skills",
    "skills install": "Install agent skills; interactive setup when called without arguments",
    "skills update": "Update installed skills; interactive setup when called without arguments",
    "update": "Check whether a newer release exists; installs nothing",
    "skills uninstall": "Uninstall managed skills; interactive setup when called without arguments",
    "models refresh": "Fetch the model list from the profile endpoint; writes provider_models only",
    "models add": "Declare a model manually with evidence=manual",
    "models use": "Set a model as the profile default; registers it as manual when undeclared",
    "models list": "List the profile's declared models",
    "image export": "Convert, compress, resize and map alpha for images and animations locally",
    "image batch": "Apply a local pipeline to a directory; resume verified results",
    "video export": "Transcode, compress, resize, trim or export video to GIF locally",
    "transform": "Apply a deterministic transform to a new file or artifact; "
    "files are not stored by default and the source is never overwritten",
    "compare": "Compute PSNR and SSIM for two artifacts; read-only, creates no artifact",
    "sheet": "Make a contact sheet from files or artifacts; save locally or to the library",
    "ops": "List available deterministic transform operations",
    "superres models": "List upscaling models, licenses, download and install state",
    "superres doctor": "Run one tile on a 32x32 image to prove the requested backend "
    "is really in use; no artifact, no weight download",
    "superres install": "Install the inference runtime and any named models; "
    "without --model it installs only the runtime; requires --accept",
    "superres run": "Run local or remote restoration or upscaling; "
    "files are not stored by default and exceeding the budget requires approval",
    "superres fetch": "Download upscaling weights pinned to a digest; requires --accept",
    "superres benchmark": "Compare upscaling models by downsampling self-consistency, "
    "PSNR/SSIM and time",
    "matting run": "Predict an alpha matte locally, on a named worker, or through a gated "
    "Replicate API model; file outputs are not stored by default",
    "matting models": "List local and hosted matting models with backend and readiness",
    "matting doctor": "Run one inference on a 64x64 image to prove the requested backend "
    "is really in use; no weight download",
    "matting install": "Install the inference runtime and any named matting models; "
    "requires --accept",
    "matting fetch": "Download matting weights pinned to a digest; requires --accept",
    "watermark identify": "Read-only check of C2PA, EXIF, XMP, IPTC, TC260 and visible "
    "or invisible marks; creates no artifact",
    "watermark metadata": "Remove AI metadata from a copy; --remove writes a new artifact",
    "watermark visible": "Remove registered visible AI marks into a new artifact",
    "watermark erase": "Erase explicit --region boxes into a new artifact; keeps the source",
    "watermark all": "Run visible, invisible and metadata removal in order as a new artifact; "
    "requires license confirmation",
    "watermark classify": "Classify a photo or its source pipeline from pixels; read-only, "
    "not provenance",
    "watermark batch": "Process a directory of images into a new directory; never overwrites "
    "the source directory; visible, metadata, all or invisible",
    "watermark video identify": "Read-only check of video AI metadata and stable visible marks",
    "watermark video metadata": "Copy a video and strip AI metadata; --remove writes an artifact",
    "watermark video visible": "Copy a video and remove a stable visible mark; writes nothing "
    "when no mark matches",
    "watermark video all": "Copy a video and remove visible marks plus AI metadata; optional "
    "pixel regeneration",
    "watermark video invisible": "Regenerate video pixels with a shared noise field to disrupt "
    "SynthID-class marks; lossy",
    "watermark video batch": "Process a directory of videos into a new directory; never "
    "overwrites the source directory",
    "watermark invisible": "Regenerate pixels to disrupt invisible watermarks; needs a GPU; "
    "an over-budget run asks first",
    "watermark resample": "Downscale then upscale to rebuild pixels; new artifact, and "
    "no claim that the watermark is gone",
    "watermark synthid": "Manual SynthID report; no upload or automatic detection",
    "watermark status": "Report the isolated raiw environment, version, capabilities and "
    "memory limit; prints no secret",
    "watermark setup": "Preview or create the isolated raiw environment; installs only "
    "with --accept",
    "watermark update": "Build and verify a new isolated raiw environment, then switch; "
    "the old environment survives a failed probe; requires --accept",
    "remote add": "Register a remote GPU endpoint; probes /v1/meta before writing config",
    "remote colab": "Register an authenticated Colab session with a matching worker installed",
    "remote list": "List registered remote endpoints; prints no credential",
    "remote status": "Read endpoint status and refresh its recorded GPU and worker digest",
    "remote inspect": "Inspect local endpoint ownership, unresolved jobs and shutdown actions",
    "remote remove": "Remove one remote endpoint registration",
    "remote jobs list": "List locally recorded remote jobs; filter by provider",
    "remote job get": "Read a remote job's local record and live status",
    "remote job resume": "Re-read a queued, running or succeeded job and fetch its result",
    "remote job retry-interrupted": "Re-enqueue only an interrupted job under the same digest",
    "remote job cancel": "Best-effort cancel; the recorded result is reported as-is",
    "deploy status": "Read-only check of the Salad/Modal worker image, readiness and "
    "registration drift",
    "deploy update": "Update a worker with --accept; Salad rename deletes the old group "
    "and also requires --yes",
    "deploy build": "Build the worker image, or the Salad queue image on top of it; "
    "explicit only; requires --accept",
    "deploy remove": "Delete a Salad container group or stop the Modal app; "
    "irreversible; requires --accept and --yes",
    "deploy secret set": "Store a deployment key privately and return only its private: reference",
    "language": "Show or set the default interface language",
    "tui": "Open the terminal workspace to manage sessions, review plans and process images",
}
for _name, _summary_en in _SUMMARY_EN.items():
    COMMANDS[_name] = replace(COMMANDS[_name], summary_en=_summary_en)


def command_summary(name: str) -> str:
    """Display summary in the active language; the command name never changes."""
    command = COMMANDS[name]
    if not i18n.is_chinese() and command.summary_en:
        return command.summary_en
    return command.summary


def select_output(argv: list[str], *, is_tty: bool = False) -> str:
    """Humans get rich output by default; --output/--agent opt into machine modes."""
    for index, token in enumerate(argv):
        if token.startswith("--output="):
            value = token.partition("=")[2]
        elif token == "--output" and index + 1 < len(argv):
            value = argv[index + 1]
        else:
            continue
        if value in {"human", "json", "jsonl"}:
            return value
    if "--agent" in argv:
        return "json"
    return "human"


def _object(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": list(required),
    }


def _geometry_descriptions() -> dict[str, str]:
    """Help text for the geometry fields, built from the shared vocabulary."""
    gemini = {
        spec.name: spec.values
        for spec in vocabulary.specs(
            "gemini", "generate_content", "gemini-3.1-flash-image", "generate"
        )
        or ()
    }
    openai = {
        spec.name: spec.values
        for spec in vocabulary.specs("openai", "images", "gpt-image-2.5-sunburst", "generate") or ()
    }
    return {
        "size": (
            "Pixel size for OpenAI image routes: "
            + ", ".join(openai["size"])
            + ", or WIDTHxHEIGHT on gpt-image-2 models (both edges divisible by 16, "
            "aspect ratio 1:3-3:1, no edge above 3840). Gemini routes reject size; "
            "use aspect_ratio and image_size."
        ),
        "aspect_ratio": (
            "Aspect ratio for Gemini image routes: " + ", ".join(gemini["aspect_ratio"]) + "."
        ),
        "image_size": (
            "Output tier for Gemini image routes: "
            + ", ".join(gemini["image_size"])
            + " (uppercase K; each model supports a subset, default 1K)."
        ),
    }


def _creation_schema(operation: str | None = None) -> dict[str, Any]:
    schema = CreationInput.model_json_schema()
    properties = schema["properties"]
    # Pydantic's runtime validators are not represented in its generated schema.
    for field in (
        "profile",
        "model",
        "mask",
        "size",
        "aspect_ratio",
        "image_size",
        "retry_of_job_id",
        "ack_duplicate_cost",
    ):
        properties[field] = properties[field]["anyOf"][0]
    for field, description in _geometry_descriptions().items():
        properties[field]["description"] = description
    properties["prompt"]["description"] = i18n.t(
        "Use --prompt TEXT, --prompt-file PATH or --prompt-stdin, never together.",
        "提示词三选一：--prompt 文本、--prompt-file 路径、--prompt-stdin。",
    )
    properties["inputs"]["description"] = i18n.t(
        "Attach in order: --input a.png --input b.jpg. With flags, generate plus inputs "
        "runs an edit; queue explicitly with edit --async. JSON: use edit and file:PATH "
        "or artifact:ID. OpenAI: 16 max; Gemini 3 / Nano Banana 2.1: 14 max; Gemini 2.5 "
        "Flash Image: 3 recommended; NovelAI: one primary. count sets outputs.",
        "按顺序附图：--input a.png --input b.jpg。generate 带图执行 edit，入队请用 edit --async。"
        "JSON 用 edit 和 file:路径 或 artifact:ID。OpenAI 最多 16 张，Gemini 3 和 Nano Banana 2.1 "
        "最多 14 张，Gemini 2.5 Flash Image 建议 3 张以内，NovelAI 限 1 张主图。count 是输出数。",
    )
    schema["allOf"] = [
        {
            "if": {"properties": {"operation": {"const": "edit"}}},
            "then": {"required": ["inputs"], "properties": {"inputs": {"minItems": 1}}},
            "else": {"properties": {"inputs": {"maxItems": 0}}},
        },
        {
            "if": {"required": ["retry_of_job_id"]},
            "then": {
                "required": ["ack_duplicate_cost"],
                "properties": {"ack_duplicate_cost": {"const": True}},
            },
        },
        {"if": {"required": ["ack_duplicate_cost"]}, "then": {"required": ["retry_of_job_id"]}},
    ]
    if operation is not None:
        properties["operation"] = {"const": operation}
    if operation == "edit":
        schema["required"].append("inputs")
        properties["inputs"]["minItems"] = 1
    elif operation == "generate":
        properties["inputs"]["maxItems"] = 0
    return schema


def _superres_models() -> list[str]:
    """The upscaling catalog, read lazily so importing the registry stays cheap."""
    from imagen_cli.application.superres import MANIFEST

    return sorted(name for name, entry in MANIFEST.items() if entry["scale"] > 1)


def _input_schema(name: str) -> dict[str, Any]:
    text = {"type": "string", "minLength": 1}
    _REF = r"^(env:[A-Za-z_][A-Za-z0-9_]*|private:[A-Za-z][A-Za-z0-9_-]{0,127})$"
    properties: dict[str, Any] = {}
    required: tuple[str, ...] = ()
    if name in {"generate", "edit"}:
        return _creation_schema(name)
    if name in {"help", "schema"}:
        properties = {"command": {"enum": list(COMMANDS)}}
        if name == "help":
            properties["agent"] = {"type": "boolean", "default": False}
    elif name == "language":
        properties = {"language": {"enum": ["en", "zh", "zh-CN"]}}
    elif name == "update":
        properties = {"install": {"type": "boolean", "default": False}}
    elif name.startswith("models "):
        properties = {"profile": text}
        required = ("profile",)
        if name == "models refresh":
            properties["send_credential"] = {"type": "boolean", "default": False}
        elif name in {"models add", "models use"}:
            properties["id"] = text
            required += ("id",)
    elif name.split()[0] in {"providers", "models"}:
        properties = dict.fromkeys(("profile", "model"), text)
    elif name.startswith("profile "):
        if name != "profile list":
            properties = {"profile": text}
            required = ("profile",)
        if name in {"profile add", "profile update"}:
            properties["config_file"] = text
            required += ("config_file",)
        elif name == "profile secret":
            properties["key_file"] = text
            required += ("key_file",)
        elif name == "profile set":
            properties.update(
                dict.fromkeys(
                    (
                        "provider",
                        "family",
                        "base_url",
                        "models_path",
                        "model_default",
                        "credential_ref",
                    ),
                    text,
                )
            )
            properties["models_path"] = {"anyOf": [text, {"type": "null"}]}
            properties["novelai_options"] = {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "auth_mode": {"enum": ["bearer", "x-api-key"]},
                    "reference_transport": {"enum": ["encoded", "raw"]},
                    "vibe_encoding_transport": {"enum": ["json", "multipart"], "default": "json"},
                },
                "description": (
                    "NovelAI authentication and reference transport (tested offline). "
                    "Model availability depends on the endpoint."
                ),
            }
            properties["key_file"] = text
            properties["revision"] = {"type": "integer", "minimum": 1, "default": 1}
            required += ("provider", "family", "base_url", "model_default")
    elif name == "session create":
        properties = dict.fromkeys(("name", "intent", "intent_file", "profile", "model"), text)
        required = ("name",)
    elif name.startswith("session ") and name not in {"session list", "session import"}:
        properties = {"session": text}
        required = ("session",)
        if name == "session fork":
            properties.update(dict.fromkeys(("from_turn", "artifact", "name"), text))
            required += ("from_turn", "name")
        elif name == "session export":
            properties["to"] = text
            required += ("to",)
        elif name == "session delete":
            properties["yes"] = {"const": True}
            required += ("yes",)
        elif name in {"session remove-artifact", "session remove-image"}:
            properties["artifact"] = {"type": "string", "pattern": "^art_[0-9a-f]{32}$"}
            properties["purge"] = {"type": "boolean", "default": True}
            required += ("artifact",)
        elif name == "session import-image":
            properties["path"] = text
            required += ("path",)
    elif name == "session import":
        properties, required = {"archive": text}, ("archive",)
    elif name.startswith("cache "):
        if name == "cache purge":
            properties = {
                "plan": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                "yes": {"const": True},
            }
    elif name.startswith("skills "):
        properties = {
            "scope": {"enum": ["project", "global"], "default": "project"},
            "skill": {
                "type": "array",
                "items": text,
                "minItems": 1,
                "description": i18n.t(
                    "Skill names (also positional); omit for all skills",
                    "技能名称（也可用位置参数）；省略则选择全部技能",
                ),
            },
            "target": {
                "type": "array",
                "items": text,
                "minItems": 1,
                "description": i18n.t(
                    "Repeat for agents; terminal mutations open a picker; "
                    "otherwise defaults to universal",
                    "可重复指定 agent；终端中的修改操作打开选择器；否则默认 universal",
                ),
            },
        }
        if name != "skills list":
            properties["force"] = {"type": "boolean", "default": False}
        if name == "skills uninstall":
            properties["yes"] = {"type": "boolean", "default": False}
    elif name == "vibe plan":
        properties = {
            "artifact_id": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "profile": {"type": "string", "minLength": 1},
            "model": {"type": "string", "minLength": 1, "maxLength": 256},
            "information_extracted": {"type": "number", "minimum": 0, "maximum": 1, "default": 1},
        }
        required = ("artifact_id", "profile", "model")
    elif name in {"vibe execute", "vibe status"}:
        properties = {"preparation_id": {"type": "string", "pattern": "^vib_[0-9a-f]{32}$"}}
        required = ("preparation_id",)
        if name == "vibe execute":
            properties["digest"] = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
            required += ("digest",)
    elif name.startswith(("job ", "batch ", "plan ")) and name != "batch submit":
        entity = name.split()[0]
        field = entity + "_id"
        prefix = {"job": "job", "batch": "bat", "plan": "pln"}[entity]
        properties = {field: {"type": "string", "pattern": f"^{prefix}_[0-9a-f]{{32}}$"}}
        required = (field,)
        if name.endswith(" wait") or name == "plan execute":
            properties["timeout"] = {
                "type": "integer",
                "default": 300,
                "minimum": 1,
                "maximum": 86400,
            }
        if name == "job cancel":
            properties["scope"] = {"enum": ["wait", "local", "remote"]}
            required += ("scope",)
        if name == "plan approve":
            properties["digest"] = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
            required += ("digest",)
    elif name == "batch submit":
        creation = _creation_schema()
        properties = {
            "requests": {"type": "array", "minItems": 1, "maxItems": 100, "items": creation},
            "concurrency": {"type": "integer", "minimum": 1, "maximum": 8, "default": 2},
        }
        schema = _object(properties, ("requests",))
        # Nested creation references still resolve against the document root.
        schema["$defs"] = creation.pop("$defs")
        return schema
    elif name == "video export":
        from .video_export_schema import input_schema

        return input_schema()
    elif name == "image batch":
        properties = {
            "directory": text,
            "to": text,
            "pipeline": text,
            "op": text,
            "preset": text,
            "recursive": {"type": "boolean", "default": False},
        }
        required = ("directory", "to")
    elif name == "image export":
        from .video_export_schema import destinations, library_options

        dimension = {"type": "integer", "minimum": 1, "maximum": 65535}
        flag = {"type": "boolean", "default": False}
        properties = {
            "file": {
                **text,
                "description": i18n.t(
                    "--file PATH with --format or --to", "--file 路径，配合 --format 或 --to"
                ),
            },
            **library_options(),
            "directory": {
                **text,
                "description": i18n.t(
                    "--directory DIR --to DIR --format FMT",
                    "--directory 目录 --to 目录 --format 格式",
                ),
            },
            "recursive": {**flag, "description": i18n.t("Mirror subdirectories", "保留子目录结构")},
            "to": {
                **text,
                "description": i18n.t(
                    "New file or separate batch directory; default FILE.imagen.EXT for --file",
                    "新文件或独立批量目录；--file 默认输出同目录 FILE.imagen.EXT",
                ),
            },
            "format": {
                "enum": [
                    "png",
                    "jpg",
                    "jpeg",
                    "webp",
                    "avif",
                    "bmp",
                    "tif",
                    "tiff",
                    "gif",
                    "tga",
                    "qoi",
                    "jp2",
                    "ppm",
                    "pcx",
                    "ico",
                    "pdf",
                    "apng",
                ],
                "description": i18n.t(
                    "Infer from --to; requires installed encoder", "可从 --to 推断；需要本机编码器"
                ),
            },
            "quality": {"type": "integer", "minimum": 1, "maximum": 100, "default": 85},
            "lossless": {**flag, "description": i18n.t("Lossless WebP", "无损 WebP")},
            "png_compression": {"type": "integer", "minimum": 0, "maximum": 9, "default": 6},
            "max_bytes": {
                "type": "integer",
                "minimum": 1,
                "description": i18n.t(
                    "JPEG/WebP/AVIF: lower quality only, fail if unreachable",
                    "JPEG/WebP/AVIF：仅降低质量，无法达到时失败",
                ),
            },
            "max_percent": {
                "type": "number",
                "exclusiveMinimum": 0,
                "maximum": 100,
                "description": i18n.t(
                    "Limit encoded size to this % of the source (lossy)",
                    "有损压缩后最大体积占原文件的百分比",
                ),
            },
            "alpha": {
                "enum": [
                    "keep",
                    "extract",
                    "invert",
                    "remove",
                    "red",
                    "green",
                    "blue",
                    "luma",
                    "mask",
                ],
                "default": "keep",
                "description": i18n.t(
                    "Extract, replace or modify transparency before resizing",
                    "缩放前提取、替换或调整透明度",
                ),
            },
            "alpha_mask": {
                **text,
                "description": i18n.t(
                    "Same-sized luminance mask for --alpha mask",
                    "--alpha mask 使用的同尺寸亮度蒙版",
                ),
            },
            "opacity": {
                "type": "number",
                "minimum": 0,
                "maximum": 100,
                "description": i18n.t("Scale alpha by this percentage", "按百分比调整不透明度"),
            },
            "animated": {
                **flag,
                "description": i18n.t("Export all animation frames", "导出全部动画帧"),
            },
            "frame": {
                "type": "integer",
                "minimum": 0,
                "maximum": 299,
                "description": i18n.t("Extract frame (zero-based)", "提取单帧，从 0 开始"),
            },
            "loop": {
                "type": "integer",
                "minimum": 0,
                "maximum": 65535,
                "description": i18n.t(
                    "Animation loop count; 0 repeats forever", "动画循环次数，0 为无限循环"
                ),
            },
            "duration_ms": {
                "type": "integer",
                "minimum": 1,
                "maximum": 65535,
                "description": i18n.t("Override frame duration in ms", "统一帧时长，毫秒"),
            },
            "background": {
                **text,
                "pattern": "^#[0-9a-fA-F]{6}$",
                "description": i18n.t(
                    "Flatten onto #RRGGBB; JPEG/BMP default white",
                    "以 #RRGGBB 铺底；JPEG/BMP 默认白色",
                ),
            },
            "percent": {"type": "number", "exclusiveMinimum": 0, "maximum": 6553500},
            "width": dimension,
            "height": dimension,
            "max_edge": {**dimension, "description": i18n.t("Shrink longest edge", "只缩小最长边")},
            "fit": {
                "enum": ["contain", "cover", "pad", "stretch"],
                "default": "contain",
                "description": i18n.t("With both width and height", "同时指定宽高时使用"),
            },
            "resample": {
                "enum": ["nearest", "box", "bilinear", "hamming", "bicubic", "lanczos"],
                "default": "lanczos",
            },
            "enlarge": {**flag, "description": i18n.t("Allow upscaling", "允许放大")},
        }
        export = _object(properties)
        export["oneOf"] = [{"required": [key]} for key in ("file", "directory", "artifact")]
        export["anyOf"] = destinations(image=True)
        export["dependentRequired"] = {
            "directory": ["to", "format"],
            "recursive": ["directory"],
            "fit": ["width", "height"],
            "loop": ["animated"],
            "duration_ms": ["animated"],
        }
        export["if"] = {"properties": {"alpha": {"const": "mask"}}, "required": ["alpha"]}
        export["then"] = {"required": ["alpha_mask"]}
        export["else"] = {"not": {"required": ["alpha_mask"]}}
        export["not"] = {
            "anyOf": [
                {"required": [a, b]}
                for a, b in (
                    ("width", "percent"),
                    ("height", "percent"),
                    ("percent", "max_edge"),
                    ("width", "max_edge"),
                    ("height", "max_edge"),
                    ("enlarge", "max_edge"),
                    ("max_bytes", "max_percent"),
                    ("animated", "frame"),
                )
            ]
        }
        return export
    elif name == "transform":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "file": text,
            "to": text,
            "store": {"type": "boolean", "default": False},
            "pipeline": text,
            "op": text,
            "preset": text,
            "session": text,
            "timeout": {
                "type": "number",
                "minimum": 0,
                "maximum": OPTION_METADATA["timeout"]["maximum"],
            },
            "budget_approval": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        }
        required = ()
    elif name == "sheet":
        properties = {
            "artifacts": {"type": "string", "minLength": 1},
            "files": {"type": "array", "items": text, "minItems": 1},
            "to": text,
            "store": {"type": "boolean", "default": False},
            "session": text,
            "columns": {"type": "integer", "minimum": 1, "maximum": 10, "default": 3},
            "cell": {"type": "integer", "minimum": 32, "maximum": 2048, "default": 256},
        }
        required = ()
    elif name == "ops":
        properties = {
            "op": text,
            "preset": text,
            "verbose": {"type": "boolean"},
        }
        required = ()
    elif name == "superres run":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "file": text,
            "to": text,
            "store": {"type": "boolean", "default": False},
            "model": text,
            "backend": text,
            "session": text,
            "tile": {"type": "integer", "minimum": 4, "default": 256},
            "overlap": {"type": "integer", "minimum": 0, "default": 16},
            "accept": {"type": "boolean", "default": False},
            "budget_approval": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "timeout": {
                "type": "number",
                "minimum": 0,
                "maximum": OPTION_METADATA["timeout"]["maximum"],
                "default": 900,
            },
        }
        required = ("model",)
    elif name == "superres models":
        properties = {"verify": {"type": "boolean", "default": False}}
        required = ()
    elif name == "superres doctor":
        properties = {
            "model": {"type": "string", "minLength": 1},
            "backend": {"enum": ["auto", "cpu", "cuda", "openvino"], "default": "auto"},
        }
        required = ()
    elif name == "superres install":
        properties = {
            "model": {"type": "string", "minLength": 1},
            "backend": {"enum": ["cpu", "cuda", "openvino"], "default": "cpu"},
            "accept": {"type": "boolean", "default": False},
        }
        required = ()
    elif name == "superres fetch":
        properties = {"model": text, "accept": {"const": True}}
        required = ("model", "accept")
    elif name == "superres benchmark":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "model": {"type": "string", "minLength": 1},
            "backend": text,
            "tile": {"type": "integer", "minimum": 32, "maximum": 2048, "default": 256},
            "overlap": {"type": "integer", "minimum": 0, "maximum": 256, "default": 16},
        }
        required = ("artifact", "model")
    elif name == "matting run":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            # Local names (birefnet-lite) and vendor paths (owner/name) share one field;
            # the enum could not express both, so the code names the valid values.
            "model": {"type": "string", "minLength": 1, "default": "birefnet-lite"},
            "backend": {"enum": ["auto", "cpu", "cuda", "openvino"], "default": "auto"},
            "tile": {"type": "integer", "minimum": 0, "maximum": 4096, "default": 0},
            "overlap": {"type": "integer", "minimum": 0, "maximum": 1024, "default": 64},
            "feather": {"type": "integer", "minimum": 0, "maximum": 64, "default": 0},
            "edge_shift": {"type": "number", "minimum": -0.5, "maximum": 0.5, "default": 0},
            "precision": {"enum": ["auto", "fp32", "fp16"], "default": "auto"},
            "accept": {"type": "boolean", "default": False},
            "session": text,
            "remote": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "accept_remote": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "max_seconds": {"type": "integer", "minimum": 1, "maximum": 86400, "default": 900},
            "budget_approval": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "timeout": {
                "type": "number",
                "minimum": 0,
                "maximum": OPTION_METADATA["timeout"]["maximum"],
                "default": 900,
            },
            # Hosted API models: the digest gate plus the vendor's own knobs.
            "accept_api": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "resolution": {"type": "integer", "minimum": 512, "maximum": 2048},
            "mask_blur": {"type": "integer", "minimum": 0, "maximum": 128, "default": 0},
            "mask_offset": {"type": "integer", "minimum": -64, "maximum": 64, "default": 0},
            "refine_fg": {"type": "boolean", "default": False},
            "replicate_key_ref": {
                "type": "string",
                "minLength": 1,
                "default": "env:REPLICATE_API_TOKEN",
            },
            "provider": {"enum": ["local", "api", "remote"], "default": "local"},
            "file": text,
            "to": text,
            "store": {"type": "boolean", "default": False},
        }
        required = ()
    elif name == "matting models":
        properties = {"verify": {"type": "boolean", "default": False}}
        required = ()
    elif name == "matting doctor":
        properties = {
            "model": {"type": "string", "minLength": 1},
            "backend": {"enum": ["auto", "cpu", "cuda", "openvino"], "default": "auto"},
        }
        required = ()
    elif name == "matting install":
        properties = {
            "model": {"type": "string", "minLength": 1},
            "backend": {"enum": ["cpu", "cuda", "openvino"], "default": "cpu"},
            "accept": {"type": "boolean", "default": False},
        }
        required = ()
    elif name == "matting fetch":
        properties = {"model": text, "accept": {"const": True}}
        required = ("model", "accept")
    elif name in {"watermark identify", "watermark metadata", "watermark visible"}:
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "session": text,
            "memory_mb": {"type": "integer", "minimum": 1},
            "remote": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "accept_remote": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "max_seconds": {"type": "integer", "minimum": 1, "maximum": 86400},
        }
        if name == "watermark metadata":
            properties["remove"] = {"type": "boolean", "default": False}
        if name == "watermark visible":
            properties["backend"] = {"enum": ["auto", "cv2", "migan", "lama"]}
            properties["sensitivity"] = {"enum": ["auto", "strict"], "default": "auto"}
            properties["mark"] = text
        required = ("artifact",)
    elif name == "watermark erase":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "regions": {
                "type": "array",
                "minItems": 1,
                "items": {"type": "string", "pattern": "^-?\\d+,-?\\d+,\\d+,\\d+$"},
            },
            "backend": {"enum": ["cv2", "migan", "lama"], "default": "cv2"},
            "inpaint_method": {"enum": ["telea", "ns"], "default": "telea"},
            "dilate": {"type": "integer", "minimum": 0, "maximum": 512, "default": 3},
            "session": text,
            "remote": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "accept_remote": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "max_seconds": {"type": "integer", "minimum": 1, "maximum": 86400},
        }
        required = ("artifact", "regions")
    elif name == "watermark classify":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "source": {"type": "boolean", "default": False},
            "remote": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "accept_remote": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "max_seconds": {"type": "integer", "minimum": 1, "maximum": 86400},
        }
        required = ("artifact",)
    elif name == "watermark resample":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "model": {"enum": sorted(_superres_models()), "default": "realesrgan-x2plus"},
            "factor": {"type": "number", "exclusiveMinimum": 0, "maximum": 1},
            "backend": {"enum": ["auto", "cuda", "openvino", "cpu"], "default": "auto"},
            "tile": {"type": "integer", "minimum": 128, "default": 256},
            "overlap": {"type": "integer", "minimum": 0, "maximum": 128, "default": 16},
            "session": text,
            "budget_approval": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        }
        required = ("artifact",)
    elif name == "watermark batch":
        properties = {
            "directory": text,
            "to": text,
            "mode": {"enum": ["visible", "metadata", "all", "invisible"], "default": "all"},
            "backend": {"enum": ["auto", "cv2", "migan", "lama"], "default": "auto"},
            "sensitivity": {"enum": ["auto", "strict"], "default": "auto"},
            "pipeline": {
                "enum": ["qwen-zimage", "qwen21-zimage", "sdxl-zimage", "chroma-zimage"],
                "default": "sdxl-zimage",
            },
            "force": {"type": "boolean", "default": False},
            "accept_license": {"type": "boolean", "default": False},
            "tile": {"type": "boolean", "default": False},
            "tile_size": {"type": "integer", "minimum": 256, "default": 1024},
            "tile_overlap": {"type": "integer", "minimum": 0, "maximum": 512, "default": 128},
            "cpu_offload": {"type": "boolean", "default": False},
            "max_resolution": {"type": "integer", "minimum": 0},
            "strength": {"type": "number", "minimum": 0, "maximum": 1},
            "seed": {"type": "integer", "minimum": 0},
            "humanize": {"type": "number", "minimum": 0, "maximum": 1},
            "unsharp": {"type": "number", "minimum": 0},
            "controlnet_conditioning_scale": {"type": "number", "minimum": 0},
            "adaptive_polish": {"type": "boolean"},
            "text_manifest": text,
            "fidelity_anchor": {"type": "boolean", "default": False},
            "vendor": text,
            "max_seconds": {"type": "integer", "minimum": 1, "maximum": 86400, "default": 3600},
        }
        required = ("directory",)
    elif name == "watermark video identify":
        properties = {"artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"}}
        required = ("artifact",)
    elif name == "watermark video metadata":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "remove": {"type": "boolean", "default": False},
            "session": text,
        }
        required = ("artifact",)
    elif name == "watermark video visible":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "mark": text,
            "backend": {"enum": ["auto", "cv2", "migan", "lama"], "default": "cv2"},
            "session": text,
            "max_seconds": {"type": "integer", "minimum": 1, "maximum": 86400, "default": 3600},
        }
        required = ("artifact",)
    elif name == "watermark video all":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "mark": text,
            "backend": {"enum": ["auto", "cv2", "migan", "lama"], "default": "cv2"},
            "include_invisible": {"type": "boolean", "default": False},
            "noise_std": {"type": "number", "minimum": 0, "maximum": 1},
            "long_side": {"type": "integer", "minimum": 16},
            "fps": {"type": "number", "exclusiveMinimum": 0},
            "batch_size": {"type": "integer", "minimum": 1},
            "seed": {"type": "integer", "minimum": 0},
            "session": text,
            "max_seconds": {"type": "integer", "minimum": 1, "maximum": 86400, "default": 3600},
        }
        required = ("artifact",)
    elif name == "watermark video invisible":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "noise_std": {"type": "number", "minimum": 0, "maximum": 1},
            "long_side": {"type": "integer", "minimum": 16},
            "fps": {"type": "number", "exclusiveMinimum": 0},
            "batch_size": {"type": "integer", "minimum": 1},
            "seed": {"type": "integer", "minimum": 0},
            "model": text,
            "device": {"enum": ["auto", "cpu", "cuda"], "default": "auto"},
            "session": text,
            "max_seconds": {"type": "integer", "minimum": 1, "maximum": 86400, "default": 7200},
        }
        required = ("artifact",)
    elif name == "watermark video batch":
        properties = {
            "directory": text,
            "to": text,
            "mode": {"enum": ["all", "visible", "metadata"], "default": "all"},
            "mark": text,
            "backend": {"enum": ["auto", "cv2", "migan", "lama"], "default": "cv2"},
            "include_invisible": {"type": "boolean", "default": False},
            "noise_std": {"type": "number", "minimum": 0, "maximum": 1},
            "long_side": {"type": "integer", "minimum": 16},
            "fps": {"type": "number", "exclusiveMinimum": 0},
            "batch_size": {"type": "integer", "minimum": 1},
            "seed": {"type": "integer", "minimum": 0},
            "max_seconds": {"type": "integer", "minimum": 1, "maximum": 86400, "default": 7200},
        }
        required = ("directory",)
    elif name in {"watermark invisible", "watermark all"}:
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "session": text,
            "pipeline": {
                "enum": ["qwen-zimage", "qwen21-zimage", "sdxl-zimage", "chroma-zimage"],
                "default": "sdxl-zimage",
            },
            "backend": {"enum": ["auto", "cv2", "migan", "lama"], "default": "auto"},
            "sensitivity": {"enum": ["auto", "strict"], "default": "auto"},
            "tile": {"type": "boolean", "default": False},
            "tile_size": {"type": "integer", "minimum": 256, "default": 1024},
            "tile_overlap": {"type": "integer", "minimum": 0, "maximum": 512, "default": 128},
            "cpu_offload": {"type": "boolean", "default": False},
            "max_resolution": {"type": "integer", "minimum": 0},
            "force": {"type": "boolean", "default": False},
            "accept_license": {"type": "boolean", "default": False},
            "budget_approval": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "memory_mb": {"type": "integer", "minimum": 1},
            "strength": {"type": "number", "minimum": 0, "maximum": 1},
            "seed": {"type": "integer", "minimum": 0},
            "humanize": {"type": "number", "minimum": 0, "maximum": 1},
            "unsharp": {"type": "number", "minimum": 0},
            "controlnet_conditioning_scale": {"type": "number", "minimum": 0},
            "adaptive_polish": {"type": "boolean"},
            "text_manifest": text,
            "fidelity_anchor": {"type": "boolean", "default": False},
            "vendor": text,
            "remote": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "accept_remote": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "max_seconds": {"type": "integer", "minimum": 1, "maximum": 86400, "default": 900},
        }
        required = ("artifact",)
    elif name == "watermark synthid":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "observation": {
                "enum": ["unchecked", "detected", "not_detected", "inconclusive"],
                "default": "unchecked",
            },
        }
        required = ("artifact",)
    elif name == "watermark status":
        properties = {}
        required = ()
    elif name == "watermark setup":
        properties = {
            "accept": {"type": "boolean", "default": False},
            "extras": {"type": "string", "pattern": "^[a-z0-9-]+(,[a-z0-9-]+)*$"},
        }
        required = ()
    elif name == "watermark update":
        properties = {
            "accept": {"type": "boolean", "default": False},
            "to": {"type": "string", "pattern": "^[0-9][0-9A-Za-z.+-]{0,31}$"},
            "extras": {"type": "string", "pattern": "^[a-z0-9-]+(,[a-z0-9-]+)*$"},
        }
        required = ()
    elif name == "remote colab":
        properties = {
            key: {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"}
            for key in ("name", "session")
        }
        required = ("name", "session")
    elif name == "remote add":
        properties = {
            "name": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "endpoint": {"type": "string", "pattern": "^https?://"},
            "credential_ref": {"type": "string", "pattern": _REF},
            "gateway_credential_ref": {"type": "string", "pattern": _REF},
        }
        required = ("name", "endpoint", "credential_ref")
    elif name in {"remote status", "remote remove", "remote inspect"}:
        properties = {"name": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"}}
        required = ("name",)
    elif name == "remote list":
        properties = {}
        required = ()
    elif name == "remote jobs list":
        properties = {"provider": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"}}
        required = ()
    elif name in {
        "remote job get",
        "remote job resume",
        "remote job retry-interrupted",
        "remote job cancel",
    }:
        properties = {"job": {"type": "string", "pattern": "^rmt_[0-9a-f]{32}$"}}
        required = ("job",)
    elif name == "deploy status":
        properties = {
            "vendor": {"enum": ["salad", "modal"]},
            "name": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "salad_key_ref": {"type": "string", "pattern": _REF},
            "worker_token_ref": {"type": "string", "pattern": _REF},
            "salad_org": text,
            "salad_project": text,
        }
        required = ("vendor",)
    elif name == "deploy update":
        properties = {
            "vendor": {"enum": ["salad", "modal"]},
            "image": text,
            "name": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "rename": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "set_env": {
                "type": "array",
                "items": {"type": "string", "pattern": "^[A-Za-z_][A-Za-z0-9_]*=.*$"},
            },
            "salad_key_ref": {"type": "string", "pattern": _REF},
            "worker_token_ref": {"type": "string", "pattern": _REF},
            "modal_token_id_ref": {"type": "string", "pattern": _REF},
            "modal_token_secret_ref": {"type": "string", "pattern": _REF},
            "salad_org": text,
            "salad_project": text,
            "modal_gpu": {**text, "examples": list(GPU_CHOICES["modal"])},
            "salad_gpu": {"enum": list(GPU_CHOICES["salad"])},
            "modal_memory_mb": {"type": "integer", "minimum": 256},
            "modal_cpu": {"type": "number", "exclusiveMinimum": 0},
            "accept": {"type": "boolean", "default": False},
            "yes": {"type": "boolean", "default": False},
            "max_seconds": {"type": "integer", "minimum": 1, "maximum": 86400, "default": 900},
        }
        required = ("vendor", "image")
    elif name == "deploy build":
        properties = {
            "tag": {"type": "string", "pattern": "^[0-9][0-9A-Za-z.+-]{0,31}$"},
            "image": text,
            "image_target": {"enum": ["worker", "salad-queue"], "default": "worker"},
            "base_image": text,
            "salad_queue_worker_url_ref": {"type": "string", "pattern": _REF},
            "matting_runtime": {"enum": ["cpu", "gpu"], "default": "cpu"},
            "push": {"type": "boolean", "default": False},
            "registry_user_ref": {"type": "string", "pattern": _REF},
            "registry_password_ref": {"type": "string", "pattern": _REF},
            "accept": {"type": "boolean", "default": False},
        }
        required = ("tag", "image")
    elif name == "deploy remove":
        properties = {
            "vendor": {"enum": ["salad", "modal"]},
            "name": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "salad_key_ref": {"type": "string", "pattern": _REF},
            "salad_org": text,
            "salad_project": text,
            "modal_token_id_ref": {"type": "string", "pattern": _REF},
            "modal_token_secret_ref": {"type": "string", "pattern": _REF},
            "accept": {"type": "boolean", "default": False},
            "yes": {"type": "boolean", "default": False},
        }
        required = ("vendor",)
    elif name == "deploy secret set":
        properties = {
            "name": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "key_file": text,
        }
        required = ("name", "key_file")
    elif name == "compare":
        properties = {
            "first": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "second": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "file": text,
            "second_file": text,
        }
        required = ()
    elif name in {"asset show", "asset delete", "asset remove"}:
        properties = {"artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"}}
        required = ("artifact",)
    elif name == "asset open":
        properties = {
            "artifact_id": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "folder": {"type": "boolean", "default": False},
        }
        required = ("artifact_id",)
    elif name == "asset save":
        properties = {
            "artifact": {"type": "string", "pattern": "^art_[0-9a-f]{32}$"},
            "path": text,
        }
        required = ("artifact", "path")
    elif name == "asset gc":
        properties = {
            "dry_run": {"type": "boolean", "default": False},
            "plan": text,
            "yes": {"const": True},
        }
    if name in {"providers", "models", "profile list", "session list"}:
        properties.update({key: OPTION_METADATA[key] for key in ("limit", "cursor")})
    if name in {
        "superres run",
        "watermark resample",
        "watermark video identify",
        "watermark video metadata",
        "watermark video visible",
        "watermark video all",
        "watermark video invisible",
    }:
        properties["remote"] = {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"}
        properties["accept_remote"] = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
        properties.setdefault("max_seconds", {"type": "integer", "minimum": 1, "maximum": 86400})
    if "accept_remote" in properties:
        properties["remote_gpu"] = {
            "enum": sorted({gpu for choices in GPU_CHOICES.values() for gpu in choices}),
            "description": i18n.t(
                "Require this GPU on --remote; verify before upload, never provision or switch.",
                "要求 --remote 端点具备此 GPU；上传前验证，不创建或切换实例。",
            ),
            "x-provider-choices": {k: list(v) for k, v in GPU_CHOICES.items()},
        }
    schema = _object(properties, required)
    if name == "image batch":
        schema["oneOf"] = [{"required": [key]} for key in ("preset", "op", "pipeline")]
    if name.startswith("watermark ") and "artifact" in properties:
        schema["required"].remove("artifact")
        schema["oneOf"] = [{"required": ["artifact"]}, {"required": ["file"]}]
        properties["file"] = {
            **text,
            "description": i18n.t(
                "Local input file; never imported.", "本地输入文件，原文件不入库。"
            ),
        }
        rules: list[dict[str, Any]] = [
            {"if": {"required": ["remote"]}, "then": {"required": ["artifact"]}},
        ]
        schema["allOf"] = rules
        if name.endswith((" identify", " classify", " synthid")):
            properties.pop("session", None)
        else:
            properties["to"] = {
                **text,
                "description": i18n.t("New local output file.", "新建本地输出文件。"),
            }
            properties["store"] = {
                "type": "boolean",
                "description": i18n.t(
                    "Store only the result with --session ID.", "配合 --session ID 仅保存结果。"
                ),
            }
            store_on = {"required": ["store"], "properties": {"store": {"const": True}}}
            rules.extend(
                [
                    {
                        "if": store_on,
                        "then": {"required": ["session"], "not": {"required": ["remote"]}},
                    },
                    {"if": {"required": ["file", "session"]}, "then": store_on},
                    {
                        "if": {"required": ["to"]},
                        "then": {
                            "not": {
                                "anyOf": [
                                    {"required": ["session"]},
                                    {"required": ["remote"]},
                                ]
                            }
                        },
                    },
                ]
            )
            if "remove" in properties:
                rules.append(
                    {
                        "if": {
                            "anyOf": [{"required": [key]} for key in ("session", "to", "store")]
                        },
                        "then": {"required": ["remove"], "properties": {"remove": {"const": True}}},
                    }
                )
    if "remote_gpu" in properties:
        schema["dependentRequired"] = {"remote_gpu": ["remote"]}
    if name == "profile set":
        # Either an existing credential reference, or a key file stored privately now.
        schema["anyOf"] = [{"required": ["credential_ref"]}, {"required": ["key_file"]}]
    if name in {"transform", "matting run", "superres run"}:
        schema["oneOf"] = [{"required": ["artifact"]}, {"required": ["file"]}]
        schema["if"] = {"required": ["store"], "properties": {"store": {"const": True}}}
        schema["then"] = {"required": ["session"], "not": {"required": ["artifact", "to"]}}
        properties["to"] = {
            **text,
            "description": i18n.t(
                "New local file; --artifact --to skips library publication.",
                "新建本地文件；--artifact 配合 --to 时不入库。",
            ),
        }
        properties["store"]["description"] = i18n.t(
            "Store with --session ID. Omit --to for library only.",
            "配合 --session ID 入库。省略 --to 则只入库。",
        )
    elif name == "compare":
        schema["anyOf"] = [
            {"required": ["first", "second"]},
            {"required": ["file", "second_file"]},
        ]
    elif name == "sheet":
        schema["anyOf"] = [{"required": ["artifacts"]}, {"required": ["files"]}]
    return schema


# Keep flag spelling and parser types aligned with the discoverable schema.
EXPORT_OPTIONS: dict[str, str] = {
    key.replace("_", "-"): spec.get("type", "string")
    for operation in ("image export", "video export")
    for key, spec in _input_schema(operation)["properties"].items()
}


def _deploy_data_schema(name: str) -> dict[str, Any]:
    text = {"type": "string"}
    flag = {"type": "boolean"}
    state = {"type": ["string", "null"]}
    code = {"type": ["integer", "null"]}
    strings = {"type": "array", "items": text}

    def record(**fields: Any) -> dict[str, Any]:
        return _object(fields, tuple(fields))

    modal = {"const": "modal"}
    salad = {"const": "salad"}
    if name == "deploy status":
        return {
            "type": "object",
            "oneOf": [
                record(
                    vendor=modal,
                    name=text,
                    endpoint=state,
                    meta={"type": "object"},
                    warnings=strings,
                ),
                record(
                    vendor=salad,
                    name=text,
                    image=text,
                    state=state,
                    instances={"type": ["object", "null"]},
                    readyz=code,
                    healthz=code,
                    meta={"type": ["object", "null"]},
                    warnings=strings,
                    remote=record(registered=flag, names=strings),
                ),
            ],
        }
    if name == "deploy update":
        return {
            "type": "object",
            "oneOf": [
                record(vendor=modal, app=text, image=text, url=text),
                record(
                    vendor=salad,
                    name=text,
                    image=text,
                    renamed={"const": False},
                    state=state,
                    readyz=code,
                ),
                record(
                    vendor=salad,
                    name=text,
                    image=text,
                    renamed={"const": True},
                    previous_name=text,
                    readyz=code,
                ),
            ],
        }
    if name == "deploy build":
        return record(image=text, tag=text, target=text, pushed=flag, manifest_normalized=flag)
    if name == "deploy remove":
        return {
            "type": "object",
            "oneOf": [
                record(vendor=modal, action={"const": "stop"}, app=text, stopped={"const": True}),
                record(
                    vendor=salad,
                    action={"const": "delete"},
                    name=text,
                    organization=text,
                    project=text,
                    deleted={"const": True},
                ),
            ],
        }
    if name == "deploy secret set":
        return record(name=text, credential_ref=text)
    raise KeyError(name)


def _data_schema(command: Command) -> dict[str, Any]:
    if command.name == "video export":
        from .video_export_schema import output_schema

        return output_schema()
    if command.name == "image batch":
        text = {"type": "string"}
        row = {"type": "object"}
        fields = {
            "directory": text,
            "to": text,
            "pipeline_sha256": text,
            "recursive": {"type": "boolean"},
            "items": {"type": "array", "items": row},
            **{key: {"type": "integer"} for key in ("total", "succeeded", "skipped", "failed")},
        }
        return _object(fields, tuple(fields))
    if command.name == "image export":
        text = {"type": "string"}
        count = {"type": "integer", "minimum": 0}
        file = {
            "path": text,
            "source": text,
            "bytes": count,
            "sha256": text,
            "format": text,
            "width": count,
            "height": count,
            "quality": {"type": ["integer", "null"]},
            "input_bytes": count,
            "saved_percent": {"type": "number"},
        }
        success = _object({**file, "ok": {"const": True}}, (*file, "ok"))
        failure = _object(
            {"path": text, "source": text, "error": text, "ok": {"const": False}},
            ("path", "source", "error", "ok"),
        )
        return {
            "type": "object",
            "oneOf": [
                _object(
                    {
                        **file,
                        "mode": {"const": "file"},
                        "stored": {"const": False},
                        "provider": {"const": "local"},
                    },
                    (*file, "mode", "stored", "provider"),
                ),
                _object(
                    {
                        **file,
                        "mode": {"const": "file"},
                        "stored": {"const": True},
                        "provider": {"const": "local"},
                        "session": text,
                        "artifact": {"type": "object"},
                    },
                    (*file, "mode", "stored", "provider", "session", "artifact"),
                ),
                _object(
                    {
                        "mode": {"const": "directory"},
                        "path": text,
                        "failed": count,
                        "succeeded": count,
                        "error": {"type": "object"},
                        "items": {"type": "array", "items": {"oneOf": [success, failure]}},
                    },
                    ("mode", "path", "failed", "succeeded", "items"),
                ),
            ],
        }
    remote_result = {
        "remote": {"type": "object"},
        "job_digest": {"type": "string"},
        "remote_job": {"type": "string"},
        "replayed": {"type": "boolean"},
        "job": {"type": "object"},
        "status": {"type": ["string", "null"]},
        "report": {"type": "object"},
    }
    if not command.available:
        # Only the actual unsupported result is advertised, not hypothetical business output.
        return _object({})
    if command.name == "language":
        return _object(
            {"language": {"type": "string"}, "saved": {"type": "boolean"}},
            ("language", "saved"),
        )
    if command.name == "update":
        return _object(
            {
                "installed": {"type": "string"},
                "latest": {"type": "string"},
                "update_available": {"type": "boolean"},
                "upgraded": {"type": "boolean"},
                "method": {"type": "string"},
                "published_at": {"type": "string"},
            },
            ("installed", "latest", "update_available"),
        )
    if command.name == "profile secret":
        return _object({"profile": {"type": "object"}}, ("profile",))
    if command.name == "tui":
        return _object({})
    if command.name == "skills":
        return {
            "type": "object",
            "anyOf": [
                _data_schema(COMMANDS[f"skills {action}"])
                for action in ("list", "install", "update", "uninstall")
            ],
        }
    if command.name == "matting run":
        schema = _data_schema(COMMANDS["transform"])
        schema["properties"].update(
            {
                "report": {"type": "object"},
                "remote": {"type": "object"},
                "job_digest": {"type": "string"},
                "remote_job": {"type": "string"},
                "status": {"type": ["string", "null"]},
                "replayed": {"type": "boolean"},
            }
        )
        schema["anyOf"] = [{"required": [key]} for key in ("artifact", "job", "path")]
        return schema
    if command.name in {"transform", "superres run"}:
        return _object(
            {
                **(remote_result if command.name == "superres run" else {}),
                "artifact": {"type": "object"},
                "mode": {"type": "string"},
                "provider": {"type": "string"},
                "source": {"type": "string"},
                "source_sha256": {"type": "string"},
                "path": {"type": "string"},
                "bytes": {"type": "integer"},
                "sha256": {"type": "string"},
                "stored": {"type": "boolean"},
                "session": {"type": "string"},
                "job": {"type": "object"},
                "artifacts": {"type": "array", "items": {"type": "object"}},
                "next_actions": {"type": "array", "items": {"type": "object"}},
                "budget": {"type": "object"},
                "error": {"type": "object"},
            }
        )
    if command.name == "sheet":
        return _object(
            {
                "artifact": {"type": "object"},
                "provider": {"type": "string"},
                "mode": {"type": "string"},
                "path": {"type": "string"},
                "bytes": {"type": "integer"},
                "sha256": {"type": "string"},
                "stored": {"type": "boolean"},
                "session": {"type": "string"},
                "sources": {"type": "array", "items": {"type": "object"}},
            },
            ("sources",),
        )
    if command.name == "matting models":
        fields = {
            **_data_schema(COMMANDS["superres models"])["properties"],
            "onnxruntime": {"type": "boolean"},
            "runtime": {"type": "object"},
            "model_names": {"type": "array", "items": {"type": "string"}},
            "verified": {"type": "boolean"},
        }
        return _object(fields, tuple(fields))
    if command.name == "superres models":
        return _object(
            {
                "models": {"type": "array", "items": {"type": "object"}},
                "providers": {"type": "array", "items": {"type": "string"}},
                "model_dir": {"type": "string"},
            },
            ("models", "providers", "model_dir"),
        )
    if command.name in {"superres install", "matting install"}:
        return _object(
            {
                "backend": {"type": "string"},
                "runtime_installed": {"type": "boolean"},
                "runtime": {"type": "object"},
                "installed": {"type": "boolean"},
                "hint": {"type": "string"},
                "models": {"type": "array", "items": {"type": "object"}},
            },
            ("backend", "runtime_installed", "installed", "models"),
        )
    if command.name in {"superres fetch", "matting fetch"}:
        return _object(
            {
                "model": {"type": "string"},
                "path": {"type": "string"},
                "bytes": {"type": "integer"},
                "sha256": {"type": "string"},
            },
            ("model", "path", "bytes", "sha256"),
        )
    if command.name == "superres benchmark":
        return _object(
            {
                "artifact": {"type": "string"},
                "reference": {"type": "array"},
                "results": {"type": "array", "items": {"type": "object"}},
            },
            ("artifact", "reference", "results"),
        )
    if command.name == "ops":
        return _object(
            {
                "operations": {"type": "array", "items": {"type": "string"}},
                "presets": {"type": "array", "items": {"type": "string"}},
                "details": {"type": "object"},
            },
            ("operations",),
        )
    if command.name == "compare":
        return _object(
            {
                "first": {"type": "string"},
                "second": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
                "width": {"type": "integer"},
                "height": {"type": "integer"},
                "identical": {"type": "boolean"},
                "psnr": {"type": ["number", "null"]},
                "ssim": {"type": "number"},
                "ssim_metric": {"type": "string"},
            },
            ("identical", "psnr", "ssim", "ssim_metric"),
        )
    if command.name.startswith("models "):
        return _object(
            {
                "models": {"type": "array", "items": {"type": "object"}},
                "model": {"type": "object"},
            }
        )
    if command.name == "skills list":
        return _object(
            {
                "skills": {"type": "array", "items": {"type": "object"}},
                "available": {"type": "array", "items": {"type": "string"}},
            },
            ("skills",),
        )
    if command.name == "skills uninstall":
        return _object(
            {
                "scope": {"type": "string"},
                "removed": {"type": "array", "items": {"type": "object"}},
                "conflicts": {"type": "array", "items": {"type": "object"}},
                "failed": {"type": "array", "items": {"type": "object"}},
            },
            ("scope", "removed", "conflicts"),
        )
    if command.name == "skills update":
        return _object(
            {
                "scope": {"type": "string"},
                "updated": {"type": "array", "items": {"type": "string"}},
                "missing": {"type": "array", "items": {"type": "object"}},
                "available": {"type": "array", "items": {"type": "string"}},
                "current": {"type": "array", "items": {"type": "string"}},
                "conflicts": {"type": "array", "items": {"type": "object"}},
                "installed": {"type": "array", "items": {"type": "object"}},
                "failed": {"type": "array", "items": {"type": "object"}},
            },
            ("scope", "updated", "current", "conflicts"),
        )
    if command.name == "skills install":
        return _object(
            {
                "scope": {"type": "string"},
                "destination": {"type": "string"},
                "installed": {"type": "array", "items": {"type": "object"}},
                "existing": {"type": "array", "items": {"type": "object"}},
                "available": {"type": "array", "items": {"type": "string"}},
                "targets": {"type": "array", "items": {"type": "string"}},
                "unsupported": {"type": "array", "items": {"type": "string"}},
                "failed": {"type": "array", "items": {"type": "object"}},
            },
            ("scope", "destination", "installed", "existing"),
        )
    if command.name == "cache audit":
        return _object(
            {
                "entries": {"type": "array", "items": {"type": "object"}},
                "plan_digest": {"type": "string"},
                "planned_bytes": {"type": "integer"},
                "count": {"type": "integer"},
            },
            ("entries", "plan_digest", "planned_bytes", "count"),
        )
    if command.name == "cache purge":
        return _object(
            {
                "dry_run": {"type": "boolean"},
                "entries": {"type": "array", "items": {"type": "object"}},
                "plan_digest": {"type": "string"},
                "planned_bytes": {"type": "integer"},
                "deleted_bytes": {"type": "integer"},
                "results": {"type": "array", "items": {"type": "object"}},
            },
            ("dry_run",),
        )
    if command.name == "plan execute":
        return _object(
            {
                "job": {"type": "object"},
                "turn": {"type": "object"},
                "artifacts": {"type": "array", "items": {"type": "object"}},
            },
            ("job", "turn", "artifacts"),
        )
    if command.name in {"generate", "edit"}:
        return _object(
            {
                "plan": {"type": "object"},
                "job": {"type": "object"},
                "turn": {"type": "object"},
                "artifacts": {"type": "array", "items": {"type": "object"}},
            }
        )
    if command.name == "worker status":
        return _object({"workers": {"type": "array", "items": {"type": "object"}}}, ("workers",))
    if command.name == "worker start":
        return _object({"worker": {"type": "object"}}, ("worker",))
    if command.name == "worker recover":
        return _object(
            {"recovered": {"type": "array", "items": {"type": "object"}}}, ("recovered",)
        )
    if command.name.startswith("vibe "):
        return _object({"preparation": {"type": "object"}}, ("preparation",))
    if command.name == "plan show":
        return _object({"plan": {"type": "object"}}, ("plan",))
    if command.name == "plan approve":
        return _object({"approval": {"type": "object"}}, ("approval",))
    if command.name == "plan retry":
        return _object(
            {
                "plan": {"type": "object"},
                "job": {"type": "object"},
                "next_actions": {"type": "array", "items": {"type": "object"}},
            }
        )
    if command.name.startswith("profile "):
        if command.name == "profile list":
            return _object(
                {
                    "profiles": {"type": "array", "items": {"type": "object"}},
                    "next_cursor": {"type": ["string", "null"]},
                },
                ("profiles", "next_cursor"),
            )
        return _object({"profile": {"type": "object"}}, ("profile",))
    if command.name in {"providers", "models"}:
        return _object(
            {
                "items": {"type": "array", "items": {"type": "object"}},
                "next_cursor": {"type": ["string", "null"]},
                "evidence": {"const": "offline_persisted"},
            },
            ("items", "next_cursor", "evidence"),
        )
    if command.name == "session fork":
        return _object({"session": {"type": "object"}}, ("session",))
    if command.name == "session export":
        return _object(
            {
                "archive": {"type": "string"},
                "session_id": {"type": "string"},
                "turns": {"type": "integer"},
                "artifacts": {"type": "integer"},
                "references": {"type": "integer"},
                "omissions": {"type": "array", "items": {"type": "object"}},
            },
            ("archive", "session_id", "turns", "artifacts", "references", "omissions"),
        )
    if command.name == "session import":
        return _object(
            {
                "session": {"type": "object"},
                "turns": {"type": "integer"},
                "artifacts": {"type": "integer"},
                "references": {"type": "integer"},
                "origin_map": {"type": "object"},
                "omissions": {"type": "array", "items": {"type": "object"}},
                "native_contexts_missing": {"type": "array", "items": {"type": "object"}},
            },
            (
                "session",
                "turns",
                "artifacts",
                "references",
                "origin_map",
                "omissions",
                "native_contexts_missing",
            ),
        )
    if command.name == "session delete":
        return _object(
            {
                "session": {"type": "object"},
                "deleted": {"type": "boolean"},
                "exported_files_untouched": {"type": "boolean"},
            },
            ("session", "deleted", "exported_files_untouched"),
        )
    if command.name in {"session remove-artifact", "session remove-image"}:
        return _object(
            {
                "session_id": {"type": "string"},
                "artifact_id": {"type": "string"},
                "removed": {"type": "boolean"},
                "purged": {"type": "boolean"},
            },
            ("session_id", "artifact_id", "removed"),
        )
    if command.name == "asset open":
        return _object(
            {
                "artifact": {"type": "string"},
                "path": {"type": "string"},
                "opened": {"enum": ["image", "folder"]},
            },
            ("artifact", "path", "opened"),
        )
    if command.name == "asset show":
        return _object(
            {
                "artifact": {"type": "object"},
                "path": {"type": ["string", "null"]},
                "available": {"type": "boolean"},
                "owners": {"type": "array", "items": {"type": "object"}},
                "producer_turn": {"type": ["object", "null"]},
                "producer_job": {"type": ["object", "null"]},
                "next_actions": {"type": "array", "items": {"type": "object"}},
            },
            ("artifact", "path", "available", "owners"),
        )
    if command.name == "asset gc":
        return _object(
            {
                "dry_run": {"type": "boolean"},
                "plan": {"type": "string"},
                "candidates": {"type": "array", "items": {"type": "object"}},
                "deleted": {"type": "array", "items": {"type": "string"}},
            },
            ("dry_run", "plan", "candidates", "deleted"),
        )
    if command.name in {"asset delete", "asset remove"}:
        return _object(
            {
                "artifact_id": {"type": "string"},
                "deleted": {"type": "boolean"},
            },
            ("artifact_id", "deleted"),
        )
    if command.name == "asset save":
        return _object(
            {
                "artifact": {"type": "string"},
                "path": {"type": "string"},
                "bytes": {"type": "integer"},
                "sha256": {"type": "string"},
            },
            ("artifact", "path", "bytes", "sha256"),
        )
    if command.name == "session import-image":
        return _object(
            {
                "session": {"type": "string"},
                "artifact": {"type": "object"},
                "path": {"type": "string"},
            },
            ("session", "artifact", "path"),
        )
    if command.name.startswith("session "):
        row = {"type": "object"}
        rows = {"type": "array", "items": row}
        if command.name == "session list":
            return _object(
                {"sessions": rows, "next_cursor": {"type": ["string", "null"]}},
                ("sessions", "next_cursor"),
            )
        properties: dict[str, Any] = {"session": row}
        if command.name in {"session show", "session resume"}:
            properties.update({"turns": rows, "references": rows, "links": rows, "artifacts": rows})
        required = tuple(properties)
        if command.name == "session resume":
            properties["next_actions"] = rows
            required += ("next_actions",)
        return _object(properties, required)
    if command.name.startswith("batch "):
        return _object(
            {
                "batch": {"type": "object"},
                "summary": {"type": "object"},
                "children": {"type": "array", "items": {"type": "object"}},
                "events": {"type": "array", "items": {"type": "object"}},
            },
            ("batch", "summary", "children", "events"),
        )
    if command.name.startswith("job "):
        return _object(
            {
                "job": {"type": "object"},
                "artifacts": {"type": "array", "items": {"type": "object"}},
                "next_actions": {"type": "array", "items": {"type": "object"}},
            },
            ("job", "artifacts", "next_actions"),
        )
    if command.name.startswith("deploy "):
        return _deploy_data_schema(command.name)
    if command.name.startswith("remote "):
        row = {"type": "object"}
        if command.name == "remote list":
            return _object({"remotes": {"type": "array", "items": row}}, ("remotes",))
        if command.name == "remote inspect":
            return _object(
                {"endpoint": row, "shutdown": {"type": "string"}}, ("endpoint", "shutdown")
            )
        if command.name == "remote remove":
            return _object({"removed": {"type": "string"}}, ("removed",))
        if command.name == "remote jobs list":
            return _object({"jobs": {"type": "array", "items": row}}, ("jobs",))
        if command.name == "remote job get":
            return _object(
                {"job": row, "live": {"type": ["object", "null"]}},
                ("job", "live"),
            )
        if command.name == "remote job resume":
            return _object(
                {"job": row, "live": row, "artifact": row, "report": row, "error": row},
                ("job",),
            )
        if command.name == "remote job retry-interrupted":
            return _object({"job": row, "live": row}, ("job", "live"))
        if command.name == "remote job cancel":
            return _object({"job": row}, ("job",))
        # Registration and status return the description plus the probed metadata.
        return _object(
            {
                "ownership": {"type": "string"},
                "reused": {"type": "boolean"},
                "name": {"type": ["string", "null"]},
                "endpoint": {"type": "string"},
                "gpu_vendor": {"type": ["string", "null"]},
                "gpu_name": {"type": ["string", "null"]},
                "gpu_vram_mb": {"type": ["integer", "null"]},
                **dict.fromkeys(
                    ("state_mode", "gpu", "worker_digest", "raiw_version", "imagen_cli_version"),
                    {"type": ["string", "null"]},
                ),
                "meta": {"type": "object"},
            },
            ("name", "endpoint", "meta"),
        )
    if command.name == "watermark synthid":
        return _object({"report": {"type": "object"}}, ("report",))
    if command.name == "watermark status":
        return _object(
            {
                "interpreter": {"type": ["string", "null"]},
                "environment": {"type": "string"},
                "supported_range": {"type": "string"},
                "known_good": {"type": "string"},
                "memory_limit": {"type": ["integer", "null"]},
                "memory_mb": {"type": ["integer", "null"]},
                "ready": {"type": "boolean"},
                "missing": {"type": "array", "items": {"type": "string"}},
                "status": {"type": "string"},
                "error": {"type": "string"},
                "raiw_version": {"type": ["string", "null"]},
                "capabilities": {"type": "object"},
                "cuda": {"type": "boolean"},
            },
            (
                "interpreter",
                "environment",
                "supported_range",
                "known_good",
                "memory_limit",
                "memory_mb",
                "ready",
            ),
        )
    if command.name in {"watermark setup", "watermark update"}:
        return _object(
            {
                "environment": {"type": "string"},
                "target": {"type": "string"},
                "packages": {"type": "array", "items": {"type": "string"}},
                "extras": {"type": "string"},
                "installed": {"type": "boolean"},
                "hint": {"type": "string"},
                "python": {"type": "string"},
                "raiw_version": {"type": ["string", "null"]},
                "capabilities": {"type": "object"},
            },
            ("environment", "target", "packages", "installed"),
        )
    if command.name in {"watermark batch", "watermark video batch"}:
        return _object(
            {
                "source": {"type": "string"},
                "output": {"type": "string"},
                "report": {"type": "object"},
            },
            ("source", "output", "report"),
        )
    if command.name in {"watermark identify", "watermark classify", "watermark video identify"}:
        return _object(
            {**remote_result, "raiw_version": {"type": ["string", "null"]}},
            ("report",),
        )
    if command.name.startswith("watermark "):
        schema = _object(
            {
                **remote_result,
                "artifact": {"type": "object"},
                "source": {"type": "string"},
                "path": {"type": "string"},
                "bytes": {"type": "integer"},
                "sha256": {"type": "string"},
                "stored": {"type": "boolean"},
                "raiw_version": {"type": ["string", "null"]},
                "warnings": {"type": "array", "items": {"type": "string"}},
            }
        )
        # Inspection and video visible with no match publish nothing.
        if command.name not in {
            "watermark metadata",
            "watermark video metadata",
            "watermark video visible",
        }:
            schema["oneOf"] = [
                {"required": ["artifact"]},
                {"required": ["path", "bytes", "sha256"]},
            ]
        return schema
    if command.name == "matting doctor":
        local = _data_schema(COMMANDS["superres doctor"])
        nullable = {"type": ["string", "null"]}
        local["properties"].update(
            {
                "precision_used": nullable,
                "weights_sha256": nullable,
                "fp16_cached": {"type": "boolean"},
            }
        )
        text = {"type": "string"}
        hosted = {
            "model": text,
            "task": {"const": "matting"},
            "backend": {"const": "api:replicate"},
            "license": text,
            "source": text,
            "version": nullable,
            "billing": text,
            "cost_note": text,
            "implemented": {"type": "boolean"},
            "api_available": {"type": "boolean"},
            "inference": {"const": False},
            "status": text,
            "hint": nullable,
        }
        return {"type": "object", "oneOf": [local, _object(hosted, tuple(hosted))]}
    if command.name == "superres doctor":
        return _object(
            {
                "providers": {"type": "array", "items": {"type": "string"}},
                "requested_backend": {"type": "string"},
                "backend": {"type": ["string", "null"]},
                "provider_used": {"type": ["string", "null"]},
                "fallback": {"type": "boolean"},
                "runtime": {"type": "object"},
                "model": {"type": ["string", "null"]},
                "weights_verified": {"type": "boolean"},
                "inference": {"type": "boolean"},
                "latency_ms": {"type": ["integer", "number", "null"]},
                "output_sha256": {"type": ["string", "null"]},
                "status": {"type": "string"},
                "missing": {"type": "array", "items": {"type": "string"}},
                "hint": {"type": "string"},
            },
            ("providers", "requested_backend", "backend", "status"),
        )
    return _object(
        {
            "commands": {"type": "array", "items": {"type": "object"}},
            "options": {"type": "object"},
            **dict.fromkeys(
                ("input_schema", "data_schema", "output_schema", "event_schema", "limits"),
                {"type": "object"},
            ),
            "manual": {"type": "string"},
        },
        (
            "commands",
            "options",
            "input_schema",
            "data_schema",
            "output_schema",
            "event_schema",
            "limits",
            "manual",
        ),
    )


def discover(name: str | None = None, *, agent: bool = False) -> dict[str, Any]:
    if name is not None and name not in COMMANDS:
        raise KeyError(name)
    commands = [COMMANDS[name]] if name else list(COMMANDS.values())
    records = []
    for command in commands:
        data_schema = _data_schema(command)
        output_schema = Result.model_json_schema()
        output_schema["properties"]["data"] = deepcopy(data_schema)
        if command.available and command.name not in {"help", "schema"}:
            alternatives = [
                deepcopy(data_schema),
                _object({}),
                _object({"error": {"type": "object"}}, ("error",)),
            ]
            if command.name.startswith("deploy "):
                alternatives.append(
                    _object(
                        {
                            "plan": {"type": "object"},
                            "plan_digest": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                        },
                        ("plan", "plan_digest"),
                    )
                )
            if "accept_remote" in _input_schema(command.name)["properties"]:
                alternatives.append(
                    _object(
                        {
                            "remote": {"type": "object"},
                            "job_digest": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                            "request": {"type": "object"},
                            "warnings": {"type": "array", "items": {"type": "string"}},
                            "error": {"type": "object"},
                        },
                        ("remote", "job_digest", "request", "error"),
                    )
                )
            output_schema["properties"]["data"] = {"anyOf": alternatives}
            output_schema["allOf"] = [
                {
                    "if": {"properties": {"ok": {"const": True}}},
                    "then": {"properties": {"data": deepcopy(data_schema)}},
                }
            ]
        record = asdict(command)
        record.pop("summary_en", None)
        record["summary"] = command_summary(command.name)
        records.append(
            {
                **record,
                "input_schema": _input_schema(command.name),
                "data_schema": data_schema,
                "output_schema": output_schema,
            }
        )
    selected = records[0] if name else None
    return deepcopy(
        {
            "commands": records,
            "options": OPTION_METADATA,
            "input_schema": selected["input_schema"] if selected else _input_schema("schema"),
            "data_schema": selected["data_schema"]
            if selected
            else _data_schema(COMMANDS["schema"]),
            "output_schema": selected["output_schema"] if selected else Result.model_json_schema(),
            "event_schema": InvocationEvent.model_json_schema(),
            "limits": {"text_bytes": 1048576, "json_bytes": 4194304, "stdin_seconds": 30},
            "manual": (
                "Input is read from stdin only when explicitly requested; query the schema first. "
                "Undelivered commands return unsupported_capability. input_schema describes "
                "planned structured semantics and does not mean the CLI parameters or provider "
                "support are implemented. data_schema for undelivered commands only describes "
                "the current empty error data. Unknown creation outcomes are not retried "
                "automatically; --yes is not cross-service authorization."
                if not i18n.is_chinese()
                else "仅显式输入才读取stdin；先查询schema。未交付命令返回unsupported_capability。"
                "input_schema描述规划的结构化语义，不代表CLI参数已实现或供应商支持。"
                "未交付命令data_schema只描述当前空错误数据。"
                "unknown不自动重试创建；--yes不是跨服务授权。"
            )
            if agent
            else "",
        }
    )
