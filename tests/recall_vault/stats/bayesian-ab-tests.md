# Bayesian A/B Tests

Notes from reworking how the team reads experiment results. We used to run a fixed-horizon t-test and stop on day 14 no matter what. People kept peeking at the p-value early, which inflates false positives badly.

## Model

For a conversion metric each arm gets a Beta-Binomial model. Start from a weak prior, Beta(1, 1), or a prior centred on last quarter's rate with the weight of about 200 visitors so it washes out quickly. After n visitors and k conversions the posterior is Beta(1 + k, 1 + n - k). No simulation is needed for the posterior itself.

## Decision Rule

Draw 100,000 samples from each arm's posterior and count how often B beats A. We ship when P(B > A) is above 95% and the expected loss of choosing B is below 0.1 percentage points. Expected loss matters more than the probability: a 96% chance of a tiny gain is not worth a risky rollout.

## Things That Bit Us

- Revenue per visitor is heavy tailed. A Beta model does not fit it; use a log-normal model or bootstrap the mean instead.
- Novelty effects. The first three days of a redesign always look great. Exclude them or wait a full week.
- Sample ratio mismatch. If the split is 50/50 but the counts come out 52/48, something in assignment is broken. Check this before reading any result.

## Peeking

Peeking is allowed with the Bayesian rule because the posterior is valid at any point, but the decision threshold still controls how often we fool ourselves. We set a minimum of 7 days and 2,000 visitors per arm before anyone looks.
