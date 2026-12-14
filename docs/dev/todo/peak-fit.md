# Peak Fit：切换、翻页、保存

目标已明确，细节待设计。

## 1. 切换 spectrum 时保存 peak fit 结果，并且落到硬盘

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
- 分组平均落地后，谱仍是按时间顺序的连续段；稳定标识用时间范围
  `(start_time, end_time)`（不新增维度）；见 [averaging.md](averaging.md)。

## 2. 翻页时保持坐标（已定：锁住当前视野，不按谱各存一套）

- 目标：连续切换/翻页查看不同 spectrum 时，保持当前 xlim/ylim（含 y-log）不变，
      下一张谱沿用同一视野，不要每张谱重新 autoscale。做成显示层的「锁定视野」开关。
- 现状：Noise 的 `plotSelectSpectrum` / `plotNoise`、Peak Fit 的 `plot_peaks` 都会
      `ax.clear()` 后重算范围；`ui_state` 只存控件值，不存坐标。

## 3. Time series 以用户改过的谱为准

- 目标：某张谱的 peak/formula 被用户在 Peak Fit 里改过并保存后，算 time series 时
      优先用这份保存结果，而不是对这张谱重新 split、重新找峰。现在 `calcSeriesItem`
      （`Orbitool/models/timeseries/functions.py`）对每张 `calibrated_spectra` 一律
      重算，完全不知道 Peak Fit 里改过什么。
- 待明确：哪些修改算数（只 formula，还是峰位置/强度/个数/tag 一起）；没改过的谱是否
      也优先用已保存结果；目标 formula 在该谱保存结果里找不到时留空还是回退自动找；
      结果里怎么标来源谱。
- 分组平均落地后，来源谱按时间范围区分（不新增维度）；见 [averaging.md](averaging.md)。
