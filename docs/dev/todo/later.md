# 放后面

想清楚了再动的方向。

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
