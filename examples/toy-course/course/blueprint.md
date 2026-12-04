# Blueprint — STAT101

## Chapter 1 — Mean and variance

- **Statistics per group with pandas** (Code) final 1/2 · ~3 pt · TD: 1 — Calling idxmax on the whole result instead of on the mean column; pandas std already divides by n-1; no ddof argument is needed
- **Mean and sample variance with NumPy** (Code) final 1/2 · ~2 pt — np.var and np.std divide by n by default: ddof=1 is required for the sample variance
- **Mean of a small series** (Question) final 1/2 · ~2 pt · TD: 1 — Forgetting the unit of the result; Summing the values incorrectly and not showing the sum
- **Sample variance and standard deviation** (Question) final 1/2 · ~3 pt · TD: 1 — Dividing by n instead of n-1 (gives 216.3 instead of 259.6 on the 2024 data); Giving the variance without squared units, or reporting the variance as the standard deviation

### Taught, never asked

- **Effect of a change of scale or unit** (Question) · td · TD: 1 — Multiplying the variance by a instead of a squared; Adding the constant b to the standard deviation

## Chapter 2 — Simple linear regression

- **Fit a line with NumPy** (Code) final 2/2 · ~3 pt · TD: 1 — np.polyfit returns the slope first, then the intercept; Taking np.corrcoef(x, y) itself instead of its [0, 1] entry; Forgetting axis labels on the figure
- **Slope and intercept of the least-squares line** (Question) final 2/2 · ~3 pt · TD: 1 — Using the sum of x*y instead of the centred sum Sxy; Computing the intercept with the wrong sign when the slope is negative; Swapping x and y
- **Coefficient of determination** (Question) final 2/2 · ~2 pt · TD: 1 — Giving r instead of R^2; Forgetting that a negative slope means a negative r while R^2 stays positive
- **Interpret the slope and predict** (Question) final 2/2 · ~2 pt — Forgetting that y is in hundreds of rides when giving the final number; Not noting whether x0 is inside the observed range (interpolation versus extrapolation)

### Taught, never asked

- **The line passes through the mean point** (Question) · td · TD: 1 — Using the intercept a as the mean of y; Looking for the mean of the fitted values in the residuals

## Chapter 3 — Estimating a proportion

- **Proportion interval in code** (Code) final 1/2 · ~2 pt — Using sum() without dividing by the length; Hard-coding n instead of len(series)
- **Confidence interval for a proportion** (Question) final 1/2 · ~3 pt · TD: 1 — Using z=1.645 (90%) for a 95% interval; Skipping the validity check n*p_hat >= 10
- **Proportion estimate and standard error** (Question) final 1/2 · ~2 pt · TD: 1 — Forgetting the square root; Using p instead of p_hat for the standard error
- **Sample size for a given margin** (Question) final 1/2 · ~3 pt · TD: 1 — Rounding to the nearest integer instead of up (1067 would be too few); Using p_hat instead of the worst case when p is unknown in advance

### Taught, never asked

- **Margin of error against level and sample size** (Question) · td · TD: 1 — Believing a higher level gives a narrower interval; Dividing the margin by 4 when n is multiplied by 4
