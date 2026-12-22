.args0 <- commandArgs(trailingOnly = FALSE)
.common0 <- file.path(dirname(sub("^--file=", "", grep("^--file=", .args0, value = TRUE)[1])), "common.R")
source(.common0)

run_r_job(c("stats", "DHARMa", "MASS", "jsonlite"), function(req, out_dir) {
  dharma_cross <- isTRUE(req$dharma_crosscheck)
  sim_B <- if (is.null(req$simulation_b)) 100L else as.integer(req$simulation_b)
  seed <- if (is.null(req$random_seed)) 42L else as.integer(req$random_seed)

  if (!is.null(req$design_csv)) {
    ddf <- read.csv(req$design_csv, check.names = FALSE, stringsAsFactors = FALSE, fileEncoding = "UTF-8")
    n_input <- nrow(ddf)
    y_col <- as.character(req$outcome_col %||% "y")
    xcols <- as.character(unlist(req$design_columns))
    assert_cols(ddf, c(y_col, xcols), "design matrix columns")
    model_vars <- c(y_col, xcols)
    off_c0 <- req$offset_column
    if (!is.null(off_c0) && nzchar(as.character(off_c0))) model_vars <- c(model_vars, as.character(off_c0))
    complete_mask <- stats::complete.cases(ddf[, model_vars, drop = FALSE])
    n_complete_case <- sum(complete_mask)
    fam_name <- if (is.null(req$family)) "gaussian" else as.character(req$family)
    link_arg <- if (!is.null(req$link) && nzchar(as.character(req$link))) list(link = as.character(req$link)) else list()
    rhs <- paste(bt(xcols), collapse = " + ")
    off_c <- req$offset_column
    if (!is.null(off_c) && nzchar(as.character(off_c))) {
      assert_cols(ddf, c(as.character(off_c)), "offset_column")
      rhs <- paste(rhs, paste0("offset(", bt(as.character(off_c)), ")"), sep = " + ")
    }
    if (isTRUE(req$no_intercept)) rhs <- paste(rhs, "- 1")
    fml <- stats::as.formula(paste(bt(y_col), "~", rhs))
    fit <- tryCatch({
      if (fam_name == "negativebinomial") {
        MASS::glm.nb(fml, data = ddf, na.action = stats::na.omit)
      } else {
        fam_obj <- do.call(fam_name, link_arg)
        stats::glm(fml, family = fam_obj, data = ddf, na.action = stats::na.omit)
      }
    }, error = function(e) e)
    if (inherits(fit, "error")) stop(conditionMessage(fit))
    coefs <- stats::coef(fit)
    covm <- stats::vcov(fit)
    ses <- sqrt(diag(covm))
    ci_mat <- stats::confint.default(fit)
    p_tab <- summary(fit)$coefficients
    pcol <- grep("^Pr", colnames(p_tab), value = TRUE)[1]
    cn <- names(coefs)
    coef_rows <- list()
    for (nm in cn) {
      est <- as.numeric(coefs[nm])
      lo <- if (nm %in% rownames(ci_mat)) as.numeric(ci_mat[nm, 1]) else NA_real_
      hi <- if (nm %in% rownames(ci_mat)) as.numeric(ci_mat[nm, 2]) else NA_real_
      pval <- if (!is.na(pcol) && nm %in% rownames(p_tab)) as.numeric(p_tab[nm, pcol]) else NA_real_
      coef_rows[[length(coef_rows) + 1L]] <- list(
        term = nm, estimate = est, std_error = as.numeric(ses[nm]),
        ci_low = lo, ci_high = hi, p_value = if (is.finite(pval)) pval else NULL,
        estimate_exp = exp(est), ci_low_exp = exp(lo), ci_high_exp = exp(hi)
      )
    }
    dharma <- list(attempted = dharma_cross, available = FALSE)
    if (dharma_cross && requireNamespace("DHARMa", quietly = TRUE) && isTRUE(fit$converged)) {
      set.seed(seed)
      sim_res <- tryCatch(DHARMa::simulateResiduals(fittedModel = fit, n = sim_B), error = function(e) e)
      if (!inherits(sim_res, "error")) {
        ut <- tryCatch(DHARMa::testUniformity(sim_res, plot = FALSE), error = function(e) NULL)
        dt <- tryCatch(DHARMa::testDispersion(sim_res, plot = FALSE), error = function(e) NULL)
        zt <- tryCatch(DHARMa::testZeroInflation(sim_res, plot = FALSE), error = function(e) NULL)
        scr <- tryCatch(as.numeric(sim_res$scaledResiduals), error = function(e) numeric(0))
        dharma <- list(
          attempted = TRUE, available = TRUE, n_sim = sim_B,
          uniformity_p = if (!is.null(ut)) extract_test_pvalue(ut) else NULL,
          dispersion_p = if (!is.null(dt)) extract_test_pvalue(dt) else NULL,
          zeroinflation_p = if (!is.null(zt)) extract_test_pvalue(zt) else NULL,
          scaled_residual_mean = if (length(scr) > 0) mean(scr, na.rm = TRUE) else NULL,
          scaled_residual_var = if (length(scr) > 1) stats::var(scr, na.rm = TRUE) else NULL
        )
      } else {
        dharma$error_message <- conditionMessage(sim_res)
      }
    }
    qm <- sim_quantile_residual_summary(fit, B = min(80L, sim_B), seed = seed, observed_y = as.numeric(stats::model.response(fit$model)))
    mm <- stats::model.matrix(fit)
    return(list(
      design_matrix_mode = TRUE,
      n_input_rows = n_input,
      n_complete_case_rows = as.integer(n_complete_case),
      n_model_obs = as.integer(stats::nobs(fit)),
      n_design_cols = as.integer(ncol(mm)),
      model_rank = as.integer(summary(fit)$rank),
      rank_deficient = as.integer(summary(fit)$rank) < ncol(mm),
      aliased_coef_count = as.integer(sum(is.na(coefs))),
      converged = isTRUE(fit$converged),
      family = fit$family$family,
      link = fit$family$link,
      aic = stats::AIC(fit),
      deviance = stats::deviance(fit),
      null_deviance = fit$null.deviance,
      formula_rhs_used = rhs,
      coefficients = coef_rows,
      covariance_matrix = mat_to_nested_list(covm),
      covariance_dimnames = as.list(cn),
      dharma = dharma,
      python_style_quantile_residual_summary = qm
    ))
  }

  df <- read.csv(req$data_csv, check.names = FALSE, stringsAsFactors = FALSE, fileEncoding = "UTF-8")
  n_input <- nrow(df)
  fcols <- if (is.null(req$factor_columns)) character(0) else unlist(req$factor_columns)
  if (length(fcols) > 0) {
    assert_cols(df, fcols, "factor_columns")
    for (fc in fcols) df[[fc]] <- factor(df[[fc]])
  }
  if (!is.null(req$reference_levels) && is.list(req$reference_levels)) {
    for (col in names(req$reference_levels)) {
      assert_cols(df, col, "reference_levels")
      ref <- as.character(req$reference_levels[[col]])
      df[[col]] <- factor(df[[col]])
      if (!(ref %in% levels(df[[col]]))) stop(paste("Reference level not observed in column", col, ":", ref))
      df[[col]] <- stats::relevel(df[[col]], ref = ref)
    }
  }
  outcome <- as.character(req$outcome)
  assert_cols(df, c(outcome), "outcome")
  fam_name <- if (is.null(req$family)) "gaussian" else as.character(req$family)
  if (!is.null(req$event_level) && nzchar(as.character(req$event_level))) {
    ev <- as.character(req$event_level)
    obs_vals <- unique(as.character(df[[outcome]]))
    if (!(ev %in% obs_vals)) stop(paste("event_level not found in outcome values:", ev))
    df[[outcome]] <- as.integer(as.character(df[[outcome]]) == ev)
  }

  terms <- req$terms
  rhs <- build_terms_rhs(terms, df, allow_smooth = FALSE)
  fml <- stats::as.formula(paste(bt(outcome), "~", rhs))

  model_vars <- c(outcome, unlist(lapply(terms, function(t) unlist(t$columns %||% c(t$column)))))
  model_vars <- unique(model_vars)
  complete_mask <- stats::complete.cases(df[, model_vars, drop = FALSE])
  n_complete_case <- sum(complete_mask)

  link_arg <- if (!is.null(req$link) && nzchar(as.character(req$link))) list(link = as.character(req$link)) else list()
  fit <- tryCatch({
    if (fam_name == "negativebinomial") {
      MASS::glm.nb(fml, data = df, na.action = stats::na.omit)
    } else {
      fam_obj <- do.call(fam_name, link_arg)
      stats::glm(fml, family = fam_obj, data = df, na.action = stats::na.omit)
    }
  }, error = function(e) e)
  if (inherits(fit, "error")) stop(conditionMessage(fit))

  coefs <- stats::coef(fit)
  covm <- stats::vcov(fit)
  ses <- sqrt(diag(covm))
  ci_mat <- stats::confint.default(fit)
  pv <- summary(fit)$coefficients
  pcol <- grep("^Pr", colnames(pv), value = TRUE)[1]
  cn <- names(coefs)
  coef_rows <- list()
  for (nm in cn) {
    est <- as.numeric(coefs[nm])
    lo <- if (nm %in% rownames(ci_mat)) as.numeric(ci_mat[nm, 1]) else NA_real_
    hi <- if (nm %in% rownames(ci_mat)) as.numeric(ci_mat[nm, 2]) else NA_real_
    pval <- if (!is.na(pcol) && nm %in% rownames(pv)) as.numeric(pv[nm, pcol]) else NA_real_
    coef_rows[[length(coef_rows) + 1L]] <- list(
      term = nm, estimate = est, std_error = as.numeric(ses[nm]),
      ci_low = lo, ci_high = hi, p_value = if (is.finite(pval)) pval else NULL,
      estimate_exp = exp(est), ci_low_exp = exp(lo), ci_high_exp = exp(hi)
    )
  }

  dharma <- list(attempted = dharma_cross, available = FALSE)
  if (dharma_cross && requireNamespace("DHARMa", quietly = TRUE) && isTRUE(fit$converged)) {
    set.seed(seed)
    sim_res <- tryCatch(DHARMa::simulateResiduals(fittedModel = fit, n = sim_B), error = function(e) e)
    if (!inherits(sim_res, "error")) {
      ut <- tryCatch(DHARMa::testUniformity(sim_res, plot = FALSE), error = function(e) NULL)
      dt <- tryCatch(DHARMa::testDispersion(sim_res, plot = FALSE), error = function(e) NULL)
      zt <- tryCatch(DHARMa::testZeroInflation(sim_res, plot = FALSE), error = function(e) NULL)
      scr <- tryCatch(as.numeric(sim_res$scaledResiduals), error = function(e) numeric(0))
      dharma <- list(
        attempted = TRUE, available = TRUE, n_sim = sim_B,
        uniformity_p = if (!is.null(ut)) extract_test_pvalue(ut) else NULL,
        dispersion_p = if (!is.null(dt)) extract_test_pvalue(dt) else NULL,
        zeroinflation_p = if (!is.null(zt)) extract_test_pvalue(zt) else NULL,
        scaled_residual_mean = if (length(scr) > 0) mean(scr, na.rm = TRUE) else NULL,
        scaled_residual_var = if (length(scr) > 1) stats::var(scr, na.rm = TRUE) else NULL
      )
    } else {
      dharma$error_message <- conditionMessage(sim_res)
    }
  }

  qm <- sim_quantile_residual_summary(fit, B = min(80L, sim_B), seed = seed, observed_y = as.numeric(fit$model[[1]]))
  mm <- stats::model.matrix(fit)
  list(
    n_input_rows = n_input,
    n_complete_case_rows = as.integer(n_complete_case),
    n_model_obs = as.integer(stats::nobs(fit)),
    n_design_cols = as.integer(ncol(mm)),
    model_rank = as.integer(summary(fit)$rank),
    rank_deficient = as.integer(summary(fit)$rank) < ncol(mm),
    aliased_coef_count = as.integer(sum(is.na(coefs))),
    converged = isTRUE(fit$converged),
    family = fit$family$family,
    link = fit$family$link,
    aic = stats::AIC(fit),
    deviance = stats::deviance(fit),
    null_deviance = fit$null.deviance,
    formula_rhs_used = rhs,
    coefficients = coef_rows,
    covariance_matrix = mat_to_nested_list(covm),
    covariance_dimnames = as.list(cn),
    dharma = dharma,
    python_style_quantile_residual_summary = qm
  )
})
