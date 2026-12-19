# Bootstrap Intervals

Quick reference for resampling when no formula fits the statistic.

Resample the rows with replacement, the same size as the original data, and recompute the statistic each time. Ten thousand resamples is plenty for a 95% interval. The percentile interval takes the 2.5th and 97.5th percentiles of the resampled statistics. The BCa interval corrects for bias and skew and is better for medians and ratios.

Resample whole clusters when the data are grouped, for example all sessions of one user together, or the interval comes out too narrow. Time series need a block bootstrap so neighbouring points stay together.

It fails for extremes such as the maximum, and it cannot rescue a sample of 12.
