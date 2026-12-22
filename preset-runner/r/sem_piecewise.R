.args0 <- commandArgs(trailingOnly = FALSE)
.common0 <- file.path(dirname(sub("^--file=", "", grep("^--file=", .args0, value = TRUE)[1])), "common.R")
source(.common0)

fit_local_one <- function(lm_spec, df, allow_extra_predictors = NULL) {
  resp <- as.character(lm_spec$response)
  preds <- if (is.null(allow_extra_predictors)) as.character(unlist(lm_spec$predictors %||% list())) else allow_extra_predictors
  assert_cols(df, c(resp, preds), "piecewise local model columns")
  rhs_str <- if (length(preds) > 0) paste(bt(preds), collapse = " + ") else "1"
  re_list <- if (!is.null(lm_spec$random_effects)) as.character(unlist(lm_spec$random_effects)) else character(0)
  re_terms <- character(0)
  if (length(re_list) > 0) {
    assert_cols(df, re_list, "random_effects")
    for (re_c in re_list) re_terms <- c(re_terms, paste0("(1 | ", bt(re_c), ")"))
    rhs_str <- paste(c(rhs_str, re_terms), collapse = " + ")
  }
  off_col <- lm_spec$offset
  if (!is.null(off_col) && nzchar(as.character(off_col))) {
    assert_cols(df, c(off_col), "offset")
    rhs_str <- paste(rhs_str, paste0("offset(", bt(as.character(off_col)), ")"), sep = " + ")
  }
  fml <- stats::as.formula(paste(bt(resp), "~", rhs_str))
  fam <- if (is.null(lm_spec$family)) "gaussian" else as.character(lm_spec$family)
  if (length(re_terms) > 0) {
    if (fam == "gaussian") lme4::lmer(fml, data = df, REML = TRUE)
    else {
      fam_obj <- switch(fam, poisson = stats::poisson(), binomial = stats::binomial(), Gamma = stats::Gamma(), stop(paste("Unsupported GLMM family:", fam)))
      lme4::glmer(fml, data = df, family = fam_obj)
    }
  } else {
    if (fam == "gaussian") stats::lm(fml, data = df)
    else if (fam == "negativebinomial") MASS::glm.nb(fml, data = df)
    else {
      fam_obj <- switch(fam, poisson = stats::poisson(), binomial = stats::binomial(), Gamma = stats::Gamma(), stop(paste("Unsupported family:", fam)))
      stats::glm(fml, family = fam_obj, data = df)
    }
  }
}

run_r_job(c("piecewiseSEM", "lme4", "MASS", "stats", "jsonlite"), function(req, out_dir) {
  if (!requireNamespace("piecewiseSEM", quietly = TRUE)) stop("piecewiseSEM missing")
  if (!requireNamespace("lme4", quietly = TRUE)) stop("lme4 missing")
  df <- read.csv(req$data_csv, check.names = FALSE, stringsAsFactors = FALSE, fileEncoding = "UTF-8")
  local_models <- req$local_models
  n_sub <- length(local_models)
  if (n_sub == 0) stop("piecewise_spec.local_models is empty")

  model_objs <- list()
  for (i in seq_len(n_sub)) {
    fit_i <- tryCatch(fit_local_one(local_models[[i]], df), error = function(e) e)
    if (inherits(fit_i, "error")) stop(paste0("Local model ", i, " failed: ", conditionMessage(fit_i)))
    model_objs[[length(model_objs) + 1L]] <- fit_i
  }

  psem_call_args <- model_objs
  corr <- if (!is.null(req$correlated_errors)) req$correlated_errors else list()
  for (ce in corr) {
    pair <- as.character(unlist(ce))
    if (length(pair) >= 2) {
      assert_cols(df, pair[1:2], "correlated_errors")
      f_ce <- as.call(list(as.symbol("%~~%"), as.symbol(pair[1]), as.symbol(pair[2])))
      psem_call_args[[length(psem_call_args) + 1L]] <- f_ce
    }
  }

  psem_fit <- do.call(piecewiseSEM::psem, psem_call_args)
  s <- summary(psem_fit)

  cstat_rows <- if (!is.null(s$Cstat) && is.data.frame(s$Cstat)) df_to_records(s$Cstat) else list()
  fisher_c <- NULL; fisher_df <- NULL; fisher_p <- NULL
  if (!is.null(s$Cstat) && is.data.frame(s$Cstat) && nrow(s$Cstat) >= 1) {
    cs <- s$Cstat
    for (cn in colnames(cs)) {
      cl <- tolower(cn)
      v <- as.numeric(cs[[cn]][1])
      if (cl == "fisher.c" || cl == "c") fisher_c <- if (is.finite(v)) v else NULL
      if (cl == "df") fisher_df <- if (is.finite(v)) v else NULL
      if (cl == "p.value" || cl == "pvalue" || cl == "p") fisher_p <- if (is.finite(v)) v else NULL
    }
  }
  not_testable_sat <- is.null(fisher_df) || (fisher_df == 0) || is.null(fisher_c) || is.null(fisher_p)

  aic_tab <- if (!is.null(s$AIC) && is.data.frame(s$AIC)) df_to_records(s$AIC) else list()
  model_aic <- NULL; model_aicc <- NULL; model_k <- NULL; model_n <- NULL
  if (!is.null(s$AIC) && is.data.frame(s$AIC) && nrow(s$AIC) >= 1) {
    at <- s$AIC
    if ("AIC" %in% colnames(at)) model_aic <- as.numeric(at$AIC[1])
    if ("AICc" %in% colnames(at)) model_aicc <- as.numeric(at$AICc[1])
    if ("K" %in% colnames(at)) model_k <- as.numeric(at$K[1])
    if ("n" %in% colnames(at)) model_n <- as.numeric(at$n[1])
  }

  # Real dAIC/dAICc comparison against saturated local-equation baseline on the same response variables
  all_vars <- unique(as.character(sapply(local_models, function(x) as.character(x$response))))
  all_table_vars <- colnames(df)
  sat_objs <- list()
  sat_err <- NULL
  for (i in seq_along(local_models)) {
    lm_spec <- local_models[[i]]
    resp <- as.character(lm_spec$response)
    others <- setdiff(all_table_vars, c(resp))
    # Use observed variables excluding id-like high-cardinality unique columns (keep numeric/categorical factor predictors with <= n/2 levels)
    ok_preds <- character(0)
    for (ov in others) {
      if (is.numeric(df[[ov]])) ok_preds <- c(ok_preds, ov)
      else {
        lv_n <- length(unique(df[[ov]]))
        if (lv_n >= 2 && lv_n <= max(2L, floor(nrow(df) / 3))) ok_preds <- c(ok_preds, ov)
      }
    }
    # Keep saturated baseline comparable: predictors = union of variables appearing anywhere in piecewise_spec predictors (not IDs)
    declared_preds <- unique(as.character(unlist(lapply(local_models, function(x) unlist(x$predictors %||% list())))))
    cand_preds <- setdiff(declared_preds, c(resp, all_vars))
    cand_preds <- intersect(cand_preds, ok_preds)
    lm_sat <- lm_spec
    lm_sat$predictors <- as.list(cand_preds)
    f_sat <- tryCatch(fit_local_one(lm_sat, df), error = function(e) e)
    if (inherits(f_sat, "error")) { sat_err <- conditionMessage(f_sat); sat_objs <- list(); break }
    sat_objs[[length(sat_objs) + 1L]] <- f_sat
  }
  daic_val <- NULL; daicc_val <- NULL; sat_aicc_val <- NULL; sat_note <- NULL
  if (length(sat_objs) == n_sub) {
    sat_fit <- tryCatch(do.call(piecewiseSEM::psem, sat_objs), error = function(e) e)
    if (!inherits(sat_fit, "error")) {
      ss <- tryCatch(summary(sat_fit), error = function(e) NULL)
      if (!is.null(ss) && !is.null(ss$AIC) && nrow(ss$AIC) >= 1) {
        sat_aicc <- as.numeric(ss$AIC$AICc[1])
        sat_aicc_val <- sat_aicc
        if (!is.null(model_aicc) && is.finite(model_aicc) && is.finite(sat_aicc)) daicc_val <- model_aicc - sat_aicc
        sat_aic <- as.numeric(ss$AIC$AIC[1])
        if (!is.null(model_aic) && is.finite(model_aic) && is.finite(sat_aic)) daic_val <- model_aic - sat_aic
      }
      sat_note <- "dAIC/dAICc = 本模型 C 统计 AIC/c 减去同变量饱和局部方程基准模型 C 统计 AIC/c（负值表示本简约模型优于饱和基准）"
    } else {
      sat_err <- conditionMessage(sat_fit)
    }
  } else if (is.null(sat_err)) {
    sat_err <- "saturated baseline model count mismatch"
  }

  coef_records <- if (!is.null(s$coefficients) && is.data.frame(s$coefficients)) df_to_records(s$coefficients) else list()
  r2_records <- if (!is.null(s$R2) && is.data.frame(s$R2)) df_to_records(s$R2) else list()

  sub_fits <- list()
  for (i in seq_along(model_objs)) {
    mo <- model_objs[[i]]
    sm_i <- summary(mo)
    sub_fits[[length(sub_fits) + 1L]] <- list(
      submodel_index = i - 1L,
      response = as.character(local_models[[i]]$response),
      n_obs = as.integer(stats::nobs(mo)),
      r_squared = if (!is.null(sm_i$r.squared)) as.numeric(sm_i$r.squared) else NULL
    )
  }

  list(
    n_local_models = as.integer(n_sub),
    piecewise_sem_version = as.character(packageVersion("piecewiseSEM")),
    fisher_c = fisher_c,
    fisher_c_df = fisher_df,
    fisher_p = fisher_p,
    not_testable_saturated = not_testable_sat,
    cstat_rows = cstat_rows,
    model_AIC = model_aic,
    model_AICc = model_aicc,
    model_K_parameters = model_k,
    model_N_obs = model_n,
    dAIC_vs_saturated_baseline = daic_val,
    dAICc_vs_saturated_baseline = daicc_val,
    saturated_baseline_AICc = sat_aicc_val,
    dAIC_note = if (!is.null(daic_val)) sat_note else paste("dAIC not computed:", if (!is.null(sat_err)) sat_err else "unavailable"),
    coef_records = coef_records,
    r2_records = r2_records,
    submodel_fits = sub_fits
  )
})
