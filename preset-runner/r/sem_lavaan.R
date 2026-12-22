.args0 <- commandArgs(trailingOnly = FALSE)
.common0 <- file.path(dirname(sub("^--file=", "", grep("^--file=", .args0, value = TRUE)[1])), "common.R")
source(.common0)

extract_fit_measures <- function(model) {
  fm_all <- lavaan::fitMeasures(model)
  wanted <- c("chisq", "df", "pvalue", "cfi", "tli", "rmsea", "rmsea.ci.lower", "rmsea.ci.upper", "srmr",
              "cfi.scaled", "tli.scaled", "rmsea.scaled", "rmsea.ci.lower.scaled", "rmsea.ci.upper.scaled", "srmr.scaled",
              "aic", "bic", "nobs")
  use <- intersect(wanted, names(fm_all))
  named_numeric_to_list(fm_all[use])
}

get_col <- function(df, nm, default = NULL) {
  if (nm %in% names(df)) return(df[[nm]])
  default
}

model_summary_block <- function(model) {
  pe <- lavaan::parameterEstimates(model, standardized = TRUE, ci = TRUE)
  keep_c <- intersect(c("lhs", "op", "rhs", "label", "est", "se", "pvalue", "ci.lower", "ci.upper", "std.all", "std.lv"), colnames(pe))
  pe_sub <- pe[, keep_c, drop = FALSE]
  pe_rows <- df_to_records(pe_sub)

  std_col <- if ("std.all" %in% colnames(pe)) "std.all" else if ("std.lv" %in% colnames(pe)) "std.lv" else NULL
  heywood_loadings <- list()
  neg_var <- list()
  for (i in seq_len(nrow(pe))) {
    if (pe$op[i] == "~~" && pe$lhs[i] == pe$rhs[i] && is.finite(pe$est[i]) && pe$est[i] < 0) {
      neg_var[[length(neg_var) + 1L]] <- pe$lhs[i]
    }
    if (pe$op[i] == "=~" && !is.null(std_col) && is.finite(pe[[std_col]][i]) && abs(pe[[std_col]][i]) > 1.0) {
      heywood_loadings[[length(heywood_loadings) + 1L]] <- paste0(pe$lhs[i], "=~", pe$rhs[i], " (std=", round(pe[[std_col]][i], 4), ")")
    }
  }

  min_eig <- tryCatch({
    clv <- lavaan::lavInspect(model, "cov.lv")
    mats <- if (is.matrix(clv)) list(clv) else clv
    vals <- numeric(0)
    for (m in mats) {
      if (is.matrix(m) && nrow(m) >= 1) vals <- c(vals, min(eigen(m, symmetric = TRUE, only.values = TRUE)$values))
    }
    if (length(vals) > 0) min(vals) else NA_real_
  }, error = function(e) NA_real_)

  fm <- extract_fit_measures(model)
  converged <- isTRUE(lavaan::lavInspect(model, "converged"))
  nobs_v <- sum(as.numeric(lavaan::lavInspect(model, "nobs")), na.rm = TRUE)

  list(
    converged = converged,
    n_obs = nobs_v,
    fit_measures = fm,
    parameters = pe_rows,
    negative_residual_variances = neg_var,
    heywood_standardized_loadings = heywood_loadings,
    min_latent_eigenvalue = if (is.finite(min_eig)) min_eig else NULL,
    latent_cov_positive_definite = if (is.finite(min_eig)) (min_eig >= -1e-8) else NULL,
    saturated_df_zero = !is.null(fm$df) && fm$df == 0
  )
}

compute_indirect_mc <- function(model, indirect_defs, mc_draws, seed) {
  out <- list()
  if (length(indirect_defs) == 0) return(out)
  th <- as.numeric(coef(model))
  nm_th <- names(coef(model))
  S <- tryCatch(vcov(model), error = function(e) NULL)
  if (is.null(S) || nrow(S) != length(th)) {
    return(list(list(error_message = "vcov(model) unavailable or dimension mismatch")))
  }
  ptab <- lavaan::parTable(model)
  free_tab <- ptab[ptab$free > 0 & !is.na(ptab$free), c("free", "label"), drop = FALSE]
  # map label -> free parameter index (1-based position in coef/vcov)
  lab_idx <- list()
  for (i in seq_len(nrow(free_tab))) {
    lb <- as.character(free_tab$label[i])
    if (nzchar(lb)) lab_idx[[lb]] <- as.integer(free_tab$free[i])
  }
  set.seed(seed)
  draws <- tryCatch(mvtnorm::rmvnorm(n = as.integer(mc_draws), mean = th, sigma = S), error = function(e) NULL)
  if (is.null(draws)) {
    # fallback independent normal draws if mvtnorm unavailable
    draws <- matrix(0, nrow = as.integer(mc_draws), ncol = length(th))
    for (j in seq_along(th)) draws[, j] <- stats::rnorm(nrow(draws), mean = th[j], sd = sqrt(max(S[j, j], 0)))
  }
  for (def in indirect_defs) {
    nm_ind <- as.character(def$name)
    # paths is list of vectors of labels, e.g. list(list("a","b"), list("c"))
    paths_list <- def$paths
    point_total <- 0.0
    draws_total <- rep(0.0, nrow(draws))
    valid <- TRUE
    for (pth in paths_list) {
      labs <- as.character(unlist(pth))
      idxs <- integer(0)
      for (lb in labs) {
        if (!is.null(lab_idx[[lb]])) {
          idxs <- c(idxs, lab_idx[[lb]])
        } else if (lb %in% nm_th) {
          idxs <- c(idxs, match(lb, nm_th))
        } else {
          valid <- FALSE
        }
      }
      if (valid && length(idxs) > 0) {
        pe_prod <- prod(th[idxs])
        point_total <- point_total + pe_prod
        draws_total <- draws_total + apply(draws[, idxs, drop = FALSE], 1, prod)
      } else {
        valid <- FALSE
      }
    }
    if (valid) {
      qs <- stats::quantile(draws_total, probs = c(0.025, 0.5, 0.975), na.rm = TRUE, names = FALSE)
      out[[length(out) + 1L]] <- list(
        name = nm_ind, method = "parametric_monte_carlo_mvnorm_of_free_parameters",
        point_estimate_product_sum = point_total,
        ci_low_95 = qs[1], median = qs[2], ci_high_95 = qs[3],
        mc_draws = nrow(draws), seed = seed,
        all_paths_found = TRUE
      )
    } else {
      out[[length(out) + 1L]] <- list(name = nm_ind, all_paths_found = FALSE, ci_low_95 = NULL, ci_high_95 = NULL, error_message = "One or more path labels not found in model labels")
    }
  }
  out
}

fit_one_sem <- function(syntax, df, req, extra_args = list()) {
  est <- if (is.null(req$estimator)) "MLR" else as.character(req$estimator)
  miss <- if (is.null(req$missing)) "fiml" else as.character(req$missing)
  std_lv <- !is.null(req$reference_loadings) && as.character(req$reference_loadings) == "std.lv"
  args <- list(model = syntax, data = df, estimator = est, missing = miss, std.lv = std_lv)
  if (!is.null(req$ordered_indicators) && length(unlist(req$ordered_indicators)) > 0) {
    ord_cols <- as.character(unlist(req$ordered_indicators))
    assert_cols(df, ord_cols, "ordered_indicators")
    args$ordered <- ord_cols
  }
  if (est == "WLSMV") args$meanstructure <- TRUE
  for (nm in names(extra_args)) args[[nm]] <- extra_args[[nm]]
  do.call(lavaan::sem, args)
}

run_r_job(c("lavaan", "mvtnorm", "jsonlite"), function(req, out_dir) {
  if (!requireNamespace("lavaan", quietly = TRUE)) stop("lavaan package missing")
  if (!requireNamespace("mvtnorm", quietly = TRUE)) stop("mvtnorm package missing (required for indirect CI draws)")
  df <- read.csv(req$data_csv, check.names = FALSE, stringsAsFactors = FALSE, fileEncoding = "UTF-8")
  for (cn in colnames(df)) {
    if (is.character(df[[cn]])) df[[cn]] <- factor(df[[cn]])
  }
  model_syntax <- as.character(req$model_syntax)

  main_fit <- tryCatch(fit_one_sem(model_syntax, df, req), error = function(e) e)
  main_block <- if (inherits(main_fit, "error")) list(error_message = conditionMessage(main_fit), converged = FALSE) else tryCatch(model_summary_block(main_fit), error = function(e) list(error_message = conditionMessage(e), converged = FALSE))

  indirects <- if (is.null(req$indirect_effects)) list() else req$indirect_effects
  mc_draws <- if (is.null(req$indirect_mc_draws)) 2000L else as.integer(req$indirect_mc_draws)
  seed <- if (is.null(req$random_seed)) 42L else as.integer(req$random_seed)
  indirect_out <- if (length(indirects) > 0) tryCatch(compute_indirect_mc(main_fit, indirects, mc_draws, seed), error = function(e) list(list(error_message = conditionMessage(e)))) else list()

  ladder <- NULL
  if (isTRUE(req$run_invariance_ladder) && !is.null(req$group_alias) && nzchar(as.character(req$group_alias))) {
    ga <- as.character(req$group_alias)
    assert_cols(df, c(ga), "group_alias")
    df[[ga]] <- factor(df[[ga]])
    glv <- levels(df[[ga]])
    if (length(glv) < 2) {
      ladder <- list(attempted = TRUE, skipped = TRUE, reason_code = "LESS_THAN_TWO_GROUPS")
    } else {
      m_cfg <- tryCatch(fit_one_sem(model_syntax, df, req, list(group = ga, group.equal = character(0), meanstructure = TRUE)), error = function(e) e)
      if (inherits(m_cfg, "error")) {
        ladder <- list(attempted = TRUE, error_message = paste("configural failed:", conditionMessage(m_cfg)))
      } else {
        m_met <- tryCatch(fit_one_sem(model_syntax, df, req, list(group = ga, group.equal = c("loadings"), meanstructure = TRUE)), error = function(e) e)
        m_sca <- tryCatch(fit_one_sem(model_syntax, df, req, list(group = ga, group.equal = c("loadings", "intercepts"), meanstructure = TRUE)), error = function(e) e)
        cfg_s <- tryCatch(model_summary_block(m_cfg), error = function(e) list(error_message = conditionMessage(e), converged = FALSE))
        met_s <- if (inherits(m_met, "error")) list(error_message = conditionMessage(m_met)) else tryCatch(model_summary_block(m_met), error = function(e) list(error_message = conditionMessage(e), converged = FALSE))
        sca_s <- if (inherits(m_sca, "error")) list(error_message = conditionMessage(m_sca)) else tryCatch(model_summary_block(m_sca), error = function(e) list(error_message = conditionMessage(e), converged = FALSE))

        get_m <- function(blk, keys) {
          fm <- blk$fit_measures
          if (is.null(fm)) return(NA_real_)
          for (k in keys) if (!is.null(fm[[k]])) return(as.numeric(fm[[k]]))
          NA_real_
        }
        # Choose ONE index variant present in all three models to never mix scaled and unscaled indices
        pick_common <- function(preferred, fallback) {
          blocks <- list(cfg_s, met_s, sca_s)
          ok_pref <- all(vapply(blocks, function(b) { fm <- b$fit_measures; !is.null(fm) && !is.null(fm[[preferred]]) && is.finite(as.numeric(fm[[preferred]])) }, logical(1)))
          if (ok_pref) return(preferred)
          fallback
        }
        cfi_key <- pick_common("cfi.scaled", "cfi")
        rmsea_key <- pick_common("rmsea.scaled", "rmsea")
        cfi_c <- get_m(cfg_s, c(cfi_key))
        cfi_m <- get_m(met_s, c(cfi_key))
        cfi_s <- get_m(sca_s, c(cfi_key))
        rmsea_m <- get_m(met_s, c(rmsea_key))
        rmsea_c <- get_m(cfg_s, c(rmsea_key))
        rmsea_s <- get_m(sca_s, c(rmsea_key))

        lrt_met <- if (!inherits(m_met, "error")) tryCatch(df_to_records(as.data.frame(lavaan::lavTestLRT(m_cfg, m_met))), error = function(e) list(list(error = conditionMessage(e)))) else list()
        lrt_sca <- if (!inherits(m_sca, "error") && !inherits(m_met, "error")) tryCatch(df_to_records(as.data.frame(lavaan::lavTestLRT(m_met, m_sca))), error = function(e) list(list(error = conditionMessage(e)))) else list()

        ladder <- list(
          attempted = TRUE, skipped = FALSE, groups = as.list(glv),
          configural = cfg_s, metric = met_s, scalar = sca_s,
          delta_cfi_metric_minus_configural = cfi_m - cfi_c,
          delta_cfi_scalar_minus_metric = cfi_s - cfi_m,
          delta_rmsea_metric_minus_configural = rmsea_m - rmsea_c,
          delta_rmsea_scalar_minus_metric = rmsea_s - rmsea_m,
          lrt_metric_vs_configural = lrt_met,
          lrt_scalar_vs_metric = lrt_sca,
          threshold_source = "literature_heuristic_delta_cfi_0.01_cheung_rensvold_2002",
          index_variant_used = list(cfi = cfi_key, rmsea = rmsea_key)
        )
      }
    }
  }

  comp_out <- list()
  if (!is.null(req$competing_syntaxes) && length(unlist(req$competing_syntaxes)) > 0) {
    for (i in seq_along(unlist(req$competing_syntaxes))) {
      cs <- as.character(unlist(req$competing_syntaxes)[[i]])
      fm_i <- tryCatch(fit_one_sem(cs, df, req), error = function(e) e)
      if (inherits(fm_i, "error")) {
        comp_out[[length(comp_out) + 1L]] <- list(model_index = i - 1L, error_message = conditionMessage(fm_i))
      } else {
        b <- model_summary_block(fm_i)
        comp_out[[length(comp_out) + 1L]] <- list(model_index = i - 1L, syntax = cs, converged = b$converged, n_obs = b$n_obs, fit_measures = b$fit_measures)
      }
    }
  }

  long_out <- NULL
  if (isTRUE(req$longitudinal)) {
    vars_l <- as.character(unlist(req$longitudinal_vars))
    waves_l <- as.character(unlist(req$longitudinal_waves))
    assert_cols(df, as.vector(outer(vars_l, waves_l, paste, sep = "_")), "longitudinal observed columns")
    clpm_lines <- character(0)
    for (wi in seq_len(length(waves_l) - 1L)) {
      w_cur <- waves_l[wi]; w_nxt <- waves_l[wi + 1L]
      for (vi in vars_l) {
        preds <- paste0(vars_l, "_", w_cur, collapse = " + ")
        clpm_lines <- c(clpm_lines, paste0(vi, "_", w_nxt, " ~ ", preds))
      }
    }
    for (wt in waves_l) {
      for (a in seq_len(length(vars_l) - 1L)) {
        for (b in (a + 1L):length(vars_l)) {
          clpm_lines <- c(clpm_lines, paste0(vars_l[a], "_", wt, " ~~ ", vars_l[b], "_", wt))
        }
      }
    }
    clpm_syn <- paste(clpm_lines, collapse = "\n")

    riclpm_lines <- character(0)
    for (vi in vars_l) {
      obs_cols <- paste0(vi, "_", waves_l, collapse = " + ")
      riclpm_lines <- c(riclpm_lines, paste0("RI_", vi, " =~ ", paste0("1*", vi, "_", waves_l, collapse = " + ")))
      for (wt in waves_l) {
        riclpm_lines <- c(riclpm_lines, paste0("w_", vi, "_", wt, " =~ 1*", vi, "_", wt))
        riclpm_lines <- c(riclpm_lines, paste0(vi, "_", wt, " ~~ 0*", vi, "_", wt))
      }
    }
    for (wi in seq_len(length(waves_l) - 1L)) {
      w_cur <- waves_l[wi]; w_nxt <- waves_l[wi + 1L]
      for (vi in vars_l) {
        preds <- paste0("w_", vars_l, "_", w_cur, collapse = " + ")
        riclpm_lines <- c(riclpm_lines, paste0("w_", vi, "_", w_nxt, " ~ ", preds))
      }
    }
    for (wt in waves_l) {
      for (a in seq_len(length(vars_l) - 1L)) {
        for (b in (a + 1L):length(vars_l)) {
          riclpm_lines <- c(riclpm_lines, paste0("w_", vars_l[a], "_", wt, " ~~ ", "w_", vars_l[b], "_", wt))
        }
      }
    }
    for (vi in vars_l) {
      for (vj in vars_l) {
        for (wt in waves_l) {
          riclpm_lines <- c(riclpm_lines, paste0("RI_", vi, " ~~ 0*w_", vj, "_", wt))
        }
      }
    }
    riclpm_syn <- paste(riclpm_lines, collapse = "\n")

    clpm_fit <- tryCatch(fit_one_sem(clpm_syn, df, req, list(meanstructure = TRUE)), error = function(e) e)
    riclpm_fit <- tryCatch(fit_one_sem(riclpm_syn, df, req, list(meanstructure = TRUE)), error = function(e) e)
    clpm_b <- if (inherits(clpm_fit, "error")) list(error_message = conditionMessage(clpm_fit)) else tryCatch(model_summary_block(clpm_fit), error = function(e) list(error_message = conditionMessage(e)))
    ric_b <- if (inherits(riclpm_fit, "error")) list(error_message = conditionMessage(riclpm_fit)) else tryCatch(model_summary_block(riclpm_fit), error = function(e) list(error_message = conditionMessage(e)))
    long_out <- list(
      waves = as.list(waves_l), variables = as.list(vars_l),
      clpm = clpm_b, ri_clpm = ric_b,
      clpm_cross_lagged_terms = if (!is.null(clpm_b$parameters)) Filter(function(r) r$op == "~", clpm_b$parameters) else list(),
      riclpm_cross_lagged_terms = if (!is.null(ric_b$parameters)) Filter(function(r) r$op == "~", ric_b$parameters) else list(),
      note_zh = "RI-CLPM 将稳定个体间随机截距与个体内状态波动分离；横断面普通 CLPM 的交叉滞后系数不等于因果效应。"
    )
  }

  list(
    lavaan_version = as.character(packageVersion("lavaan")),
    main_model = main_block,
    indirect_effects_mc = indirect_out,
    invariance_ladder = ladder,
    competing_models = comp_out,
    longitudinal = long_out
  )
})
