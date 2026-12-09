# 后处理内存审查与 L0 修复（2026-10-31）

## 结论

`l0_smooth` 的峰值工作集从 **427 B/px 降到 117–128 B/px**（3.5×），
同尺寸耗时从 **67 s 降到 19 s**（3072²）。9.4 MP 图像现在能通过隔离
worker 的默认 2 GiB 额度；旧实现需要 3.24 GB，在同样的额度下直接
`MemoryError`。

## 测量（Linux，VmHWM 峰值增量）

| 算子 | B/px（1 MP） | 1 MP 耗时 |
|---|---:|---:|
| kuwahara | 473 | 1.19 s |
| l0_smooth（旧） | 427 | 5.57 s |
| guided | 418 | 2.24 s |
| rtv_smooth | 305 | 34.6 s |
| wls_smooth | 249 | 20.7 s |
| bilateral | 185 | 2.21 s |
| nl_means | 177 | 28.1 s |
| weighted_median | 170 | 3.17 s |
| dehaze | 153 | 0.28 s |
| domain_transform | 145 | 0.47 s |
| total_variation | 145 | 1.11 s |
| clahe | 99 | 0.06 s |
| l0_smooth（新） | 117–128 | 2.96 s |

`MAX_WORKING_BYTES` = 2 GiB，所以在旧实现下 L0 超过约 5 MP 就必然失败，
而 `check_budget` 对 `kuwahara`、`guided`、`bilateral`、`nl_means`、`dehaze`
等算子根本没有估算（默认 0 B/px），失败时只会在 worker 里得到一个笼统的
"not enough memory"。

## 根因

1. `filters_structure._input` 全用 float64 RGB（24 B/px），L0 再做 3 通道
   `complex128` FFT（48 B/px），每轮 22 次迭代反复分配整幅临时数组。
2. 预算表把 L0 估成 512 B/px，其余 numpy 算子估成 0；估算和实际分配脱节。
3. worker 的 `RLIMIT_AS` 固定为"当前地址空间 + 2 GiB"，**用户确认大图后
   额度并不会提高**，所以"继续"按钮换不来能跑完的运行。

## 改动

- `l0_smooth` 重写为 float32 全链路、`rfft2`/`irfft2` 半频谱、逐通道变换、
  预分配 `dx`/`dy`/`divergence`/`denominator` 缓冲，用切片代替 `np.roll`。
  半二次阈值仍然跨通道联合判定（与论文和 OpenCV 一致），边界仍为周期边界。
- 阈值比较由 `< λ/β` 改为 `≤ λ/β`（零梯度判定），与论文和 OpenCV
  `threshold(mag, λ/β, THRESH_BINARY)` 对齐；8-bit 结果差异 ≤ 1。
- `check_budget`：L0 估算 512 → 128 B/px；补齐 kuwahara(512)、guided(448)、
  bilateral(192)、nl_means(192)、total_variation(160)、clahe(128)、dehaze(160)。
- `postprocess_worker._run`：先做预算预检，再按"已批准的估算 × 1.5"设置
  `RLIMIT_AS`，低于 2 GiB 时仍用 2 GiB。
- `default_timeout(pipeline, pixels)`：120 s 固定截止改为
  `120 + Σ(每算子 s/MP) × MP`，4K 的 `rtv_smooth`（实测 332 s）不再被
  120 s 杀掉。`execute` 和 `local_processing.submit` 都从图片头读取像素数。

## 4K / 8K 验证（隔离 worker 端到端）

| 场景 | 是否询问 | 耗时 | 截止 | 地址空间额度 |
|---|---|---:|---:|---:|
| 4K l0_smooth | 否 | 16.8 s | 153 s | 2 GiB |
| 4K kuwahara | 是（4050 MiB） | 13.8 s | 137 s | 6075 MiB |
| 4K guided | 是（3544 MiB） | 14.7 s | 145 s | 5315 MiB |
| 4K wls_smooth | 是（4050 MiB） | 173.9 s | 327 s | 6075 MiB |
| 4K nl_means | 否 | 239.2 s | 410 s | 2 GiB |
| 4K rtv_smooth | 是（4050 MiB） | 332.0 s | 452 s | 6075 MiB |
| 8K l0_smooth | 是（输入 32 MP + 内存 4050 MiB） | 65.2 s | 253 s | 6075 MiB |

4K = 3840×2160（8.3 MP），8K = 7680×4320（33.2 MP）。修复前这六项里
除 L0 外都会先撞上 120 s 截止或 2 GiB 额度。


## 对照官方实现（OpenCV ximgproc `l0Smooth`）

- 输入 8U → **CV_32F**，不是 float64；频谱按通道分开存放。
- 分母 `1 + β·(|F(∂x)|² + |F(∂y)|²)` 是**实数平面，各通道共用**，每轮不新建三通道副本。
- 梯度幅值跨通道求和后统一阈值化（我们保持一致）。
- 迭代结构相同：`β = 2λ`，`β` 到 1e5 为止，每轮一次前向 DFT、一次逆向 DFT。

新版在 dtype、逐通道变换、共用实数分母三点上与参考实现一致；仍保留
numpy 的 rfft 半频谱（OpenCV 用完整复数谱），比参考更省内存。

## 验证

- `tests/unit/test_l0_memory.py`：与 float64 参考解最大差 ≤ 2；1024² 峰值
  < 160 B/px。
- `tests/unit/test_postprocess_budget.py`：16 MP L0 不再需要审批；
  kuwahara/guided/bilateral/nl_means/dehaze 在 4000² 触发工作内存预算。
- `tests/unit/test_postprocess_worker.py`：已批准估算会抬高地址空间额度。
- 全量 `pytest`：1831 passed, 5 skipped；ruff、mypy strict 通过。
- 隔离 worker 端到端：3072² L0 20.4 s 成功（`linux_address_space_plus_2048mib`）。
- RLIMIT 对照：同样 ceiling（VSZ + 1 GiB）下，旧实现在 2048² 于 1.9 s
  `MemoryError`，新实现 7.9 s 完成。

## 未做（仍会失败的地方）

- `kuwahara`、`guided`、`wls_smooth`、`rtv_smooth` 仍是 float64 全幅缓冲
  （约 250–470 B/px）。4K 下它们会先询问再运行；不询问就跑到 4K 需要把
  这些算子也降到 float32 或流式重建，属于下一轮工作。
- `weighted_median`、`nl_means` 的 Python 行/邻域循环是耗时主因：4K 的
  `nl_means` 仍要 4 分钟。截止时间已按算子成本放大，但吞吐没有改善。
- 8K 以上的输入需要用户逐次批准（输入 32 MP、工作内存两道预算），这是
  设计行为，不是缺陷。
