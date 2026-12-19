# Mixed Effects Models

Working notes for the reading-time study, where each participant reads many passages and each passage is read by many participants.

## Why Not Plain Regression

Measurements from the same participant are correlated. Ordinary least squares treats 40 readings from one person as 40 independent facts, so the standard errors come out far too small. A mixed model adds random intercepts for participant and for passage, which is the crossed random effects design.

## Formula

In lme4 syntax: `log_rt ~ condition * length + (1 + condition | participant) + (1 | passage)`. The random slope for condition lets each participant react to the manipulation differently. Keep the maximal structure the design justifies, then simplify only if the model fails to converge.

## Convergence Problems

- Scale continuous predictors first. Passage length in characters next to a 0/1 condition makes the optimizer struggle.
- A singular fit usually means a random effect variance is estimated at zero. Drop the correlation term before dropping the slope.
- Try a different optimizer, such as bobyqa, before giving up on the structure.

## Reporting

Report fixed effects with confidence intervals from the profile likelihood, not Wald intervals. Report the random effect standard deviations too, because readers want to know how much people differ. Degrees of freedom are not well defined here; use the Satterthwaite approximation when a p-value is required.
