# Todo

来源：`AverageScans` 崩溃调查。根因是混合扫描列表里存在 FT profile 为空的扫描，交给
`AverageScans` 即崩溃。

> 完成一项就直接删掉，不留归档——本文件只记录未完成的事项。

以下按 待办 / 待评估 / 数据侧 归类。

## 待办

### 1. `MassOptions` 容差单位错 10⁶ 倍（优先级最高）
- [ ] 改 `thermo.py` 的 `Extensions.AverageScans(self.rawfile, average_list,
      MassOptions(rtol, ToleranceUnits.ppm))`（活动那处 + 上面注释掉的那处）。
- 事实：UI 是 ppm 框（`FileUiPy.py:255` 写入 `rtol = 框值 * 1e-6`，默认 1.0 ppm），
  模型存的是**比率**（`file_tab.py:13-14` 默认 `1e-6`），全仓其它消费者也按比率用
  （如 `models/spectrum/_average.pyx:29` `atol = rtol*np.sqrt(mass1/200)*mass1`）；
  只有这一处把它标成 `ToleranceUnits.ppm` → 实际是 **1e-6 ppm ≈ 1e-12 相对容差**，
  比用户意图紧 10⁶ 倍。
- 官方例程（`RawFileReaderExample.py` / `Program.cs`）是
  `Extensions.DefaultMassOptions(rawFile)` + `options.Tolerance = 5.0` + `ToleranceUnits.ppm`；
  实测 `DefaultMassOptions(raw)` 给出的是 `Tolerance=0.5, ToleranceUnits=amu`。
- `MassOptions` 的构造实测只有 `()`、`(Double, ToleranceUnits, Int32 precision)`、
  `(IMassOptionsAccess)` —— **没有** 2 参数版本，第三参数名是 `precision`。
- ⚠️ **改它会改变结果**（分段数据的平均谱会变），需在提交说明里写清楚；
  并且要决定用 `rtol * 1e6` 还是改成 `DefaultMassOptions`。
- 关联小问题：file tab 的 ppm 框**只写不读**（其它 tab 都有 `*1e6` 回显），
  已有工作区里框内显示值可能与 `info.rtol` 不一致。

### 2. 非 Thermo 路径 `reader` 未绑定
- [ ] `models/file/file.py` 的 `get_spectrum_from_info`：`if origin == PATH_TYPE.THERMO.value:`
      之外没有任何分支，`reader` 永远未赋值 → 调用处 `UnboundLocalError`
      （`PATH_TYPE` 只有 `THERMO` / `HDF5`）。
- 建议：对不支持的 origin 抛一个明确的错误，而不是靠未绑定变量炸。

### 3. 空窗口返回时丢弃 `last_reader`
- [ ] `get_spectrum_from_info` 在 `ret is None` 时返回 `None, None`，调用方于是把 reader 丢掉，
      下一个同文件的窗口**重新打开** .RAW（每个 reader 约 11 MB 工作集，实测）。
- 现状：已经把 reader 显式 `close()`（不再等 GC），但"反复重开"仍在。
- 建议（**需拍板**）：返回 `None, LastReader(path=self.path, reader=reader)` 让调用方继续复用，
      代价是这个 reader 会一直开着（11 MB）直到路径变化。哪种更划算取决于实际文件大小与数量。

### 4. 日志轮转不删旧文件
- [ ] `Orbitool/logger.py:13` 的 `TimedRotatingFileHandler(LOG_PATH, when="midnight")`
      **没设 `backupCount`**（默认 0 = 保留全部）→ 轮转出来的 `log.txt.<date>` 永不删除。
- 建议：给一个上限（例如 `backupCount=7`）。

### 5. 每窗口一行 DEBUG 日志要不要长期留（**需拍板**）
- [ ] `thermo.py` 每次 `AverageScans` 成功后一行 `AverageScans ok …`（诊断期加的）。
- 量级：默认「每 2h5m」约 5 行/夜；「每 N 张谱」与窗口数同阶（2 万次扫描 / N=10 → 约 2 千行、约 200 KB / 次 denoise）。
- 选项：① 长期保留；② 只在异常时打（如 `distinct > 1` 或 `ScansCombined != requested`）；
      ③ 挂到 `setting.debug` 下（已有 `NO_MULTIPROCESS` / `thread_block_gui` 两个先例）。

## 待评估（证据不足，先记着）

- [ ] `to_spectrum_filter` 只取 `GetMassRange(0)`（**只有第 0 段**）→ 分段扫描的
      filter 签名看不见段数/后续段。本轮崩溃**已排除**与此有关，但对分段数据是否正确仍待评估。
- [ ] 损坏缓存目前是 **per reader 实例**；多文件工作区里 reader 每个窗口重建（实测 `call#` 恒为 1），
      所以损坏文件每个受影响窗口都要重学一次（约 +250 ms）。提升为按路径的会话级可省掉 ——
      但会引入 reader 之外的状态，**已决定暂不做**。

## 数据侧（不是代码问题）

- [ ] 那批 `Z:\FileRequests\其无能名的文件收集20261006\Neg_sample_*.raw`（233 个）建议抽查或重导：
      已确认 `Neg_sample_20220605062321.raw` 里 87 条扫描中有 2 条完全没有 profile 数据、
      1 条被截断（7363 点 vs 正常 2.5–5.7 万）。程序现在不会再崩，但数据本身的损伤修不了。

## 零散待办

- 校准时 detail 的 next ion 和双击 ion 跳转
- 文件找不到时给出提示！
- 校准参数导出

## Peak Fit：切换、翻页、保存（目标已明确，细节待设计）

### 1. 切换 spectrum 时保存 peak fit 结果，并且落到硬盘
- 目标：在 Peak Fit 里对一张谱做完 split、改 formula/峰并保存后，切到别的谱再切回来，
      结果还在；重启程序打开 workspace 也在。现在 `PeakFitInfo`
      （`Orbitool/models/workspace/peak_fit.py`）只有当前谱一份，`showSelect`
      （`Orbitool/UI/PeakFitUiPy.py`）一切谱就整份覆盖。
- 性能：切回来直接恢复结果，不再重跑 `splitPeaks`、formula 计算和 residual。
- 待设计（用户明确要先考虑）：存什么粒度（fitted peak 参数/formula/tag/筛选状态；
      峰曲线可由参数重算，residual 可按需重算）；用什么键（calibrated spectrum 的稳定
      标识，不要用会变的列表下标）；什么时候写盘、什么时候读盘。现状是 workspace 用
      proxy 临时文件、`info` 在内存里等保存才落盘，运行中哪些该立即写、哪些不该，
      要先理清，别把读写时序弄得更乱。

### 2. 翻页时保持坐标（已定：锁住当前视野，不按谱各存一套）
- 目标：连续切换/翻页查看不同 spectrum 时，保持当前 xlim/ylim（含 y-log）不变，
      下一张谱沿用同一视野，不要每张谱重新 autoscale。做成显示层的「锁定视野」开关。
- 现状：Noise 的 `plotSelectSpectrum` / `plotNoise`、Peak Fit 的 `plot_peaks` 都会
      `ax.clear()` 后重算范围；`ui_state` 只存控件值，不存坐标。

### 3. Time series 以用户改过的谱为准
- 目标：某张谱的 peak/formula 被用户在 Peak Fit 里改过并保存后，算 time series 时
      优先用这份保存结果，而不是对这张谱重新 split、重新找峰。现在 `calcSeriesItem`
      （`Orbitool/models/timeseries/functions.py`）对每张 `calibrated_spectra` 一律
      重算，完全不知道 Peak Fit 里改过什么。
- 待明确：哪些修改算数（只 formula，还是峰位置/强度/个数/tag 一起）；没改过的谱是否
      也优先用已保存结果；目标 formula 在该谱保存结果里找不到时留空还是回退自动找；
      结果里怎么标来源谱。

## 放后面

- [ ] **formula 的系统配置 vs 参数设置**：有些项也许该进系统设置、不必每份 workspace
      各存一份（现在在 `FormulaInfo`，全局默认在 `setting.json`）。**暂时不改**，
      等想清楚再定。
- [ ] **降噪栏的逐峰噪声**：方向 B —— 每个峰单独拟合局部噪声（不是只用全局/质量点噪声
      曲线在峰位置采样）。**不着急**，先记目标；局部窗口、拟合形式、与现有
      `denoiseWithParams` 的关系都待定。
- [ ] **分峰算法替换/切换**：别人研究完后由我接手；保持 `BaseFunc` 抽象，把新实现包成
      新子类，在 Peak Shape tab 加算法选择（随 workspace 保存），默认仍是
      `NormalDistributionFunc`。**现在只记目标，不动代码**；若对方只给 MATLAB，先按公式
      重写。

## 数据平均：多套设置一次跑完，同一时间段多张谱（目标已明确）

### A. 配置多套「设置」，跑一次全部产出
- 目标：现在要换一份 filter 设置把整个平均流程跑一遍，再换一份跑一遍，再换第三份跑
      一遍；以后允许配置多套设置（就是 File tab 现在 Spectrum filters / scan stats
      filters 表里的内容），**跑一次**同时产出每组的结果。每组设置在每个时间段各出一张
      平均谱，因此同一时间段会平行存在多张谱。
- 待明确：一套设置是否只含这两张 filter 表，还是也含平均间隔/rtol（建议间隔和 rtol
      保持全局，否则各组窗口对不齐）；每套设置要不要用户命名（列表里必须能区分）；
      没有命中任何一套设置的扫描怎么处理（建议忽略并计数）。
- 保存形式先不纠结，属于过渡设计。

### B. 每张平均谱的设置差异要能导出
- 目标：同一时间段多张谱时，导出要说明每张谱按哪套设置、哪些扫描平均而来（设置差异、
      扫描数、源文件、时间范围），供后续对照。
- 导出格式暂不决定（用户明确先不回答），等 A 的产品形态定了再定。

### C. 下游按组分析
- 目标：time series / 分析要能同时看到同一时间段的多个平行结果，按设置分组对比，
      不能让两组因 `start_time` 相同混成一条。`SpectrumInfo` 目前没有组标识，时间又取
      `start_time`；加组维度的具体方式后续再定。
