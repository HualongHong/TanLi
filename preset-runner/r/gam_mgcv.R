.args0 <- commandArgs(trailingOnly = FALSE)
.common0 <- file.path(dirname(sub("^--file=", "", grep("^--file=", .args0, value = TRUE)[1])), "common.R")
source(.common0)

run_r_job(c("mgcv", "jsonlite"), function(req, out_dir) {
  if (!requireNamespace("mgcv", quietly = TRUE)) stop("mgcv package not available")
  df <- read.csv(req$data_csv, check.names = FALSE, stringsAsFactors = FALSE, fileEncoding = "UTF-8")
  n_input <- nrow(df)
  for (cn in colnames(df)) {
    if (is.character(df[[cn]])) df[[cn]] <- factor(df[[cn]])
  }
  outcome <- as.character(req$outcome)
  assert_cols(df, c(outcome), "outcome")
  terms <- req$terms
  rhs <- build_terms_rhs(terms, df, allow_smooth = TRUE)
  fml <- stats::as.formula(paste(bt(outcome), "~", rhs))

  fam_name <- if (is.null(req$family)) "gaussian" else as.character(req$family)
  link_arg <- if (!is.null(req$link) && nzchar(as.character(req$link))) list(link = as.character(req$link)) else list()
  fam_obj <- do.call(fam_name, link_arg)
  method <- if (is.null(req$method)) "REML" else as.character(req$method)

  m <- mgcv::gam(fml, family = fam_obj, data = df, method = method)
  sm <- summary(m)
  s_tab <- sm$s.table
  s_rows <- df_to_records(as.data.frame(s_tab))

  edf_ratios <- list()
  n_smooths <- 0L
  edf_above_ratio <- 0L
  thr <- if (is.null(req$edfratio_threshold)) 0.8 else as.numeric(req$edfratio_threshold)
  for (t in terms) {
    if (!is.null(t$kind) && t$kind %in% c("smooth", "tensor")) {
      col <- unlist(t$columns %||% c(t$column))[1]
      lbl <- if (!is.null(t$kind) && t$kind != "smooth") paste0(if (!is.null(t$smooth_type)) t$smooth_type else "te", "(", col) else paste0("s(", col)
      hit <- which(startsWith(rownames(s_tab), lbl))
      if (length(hit) >= 1) {
        n_smooths <- n_smooths + 1L
        idx <- hit[1]
        edf_val <- as.numeric(s_tab[idx, "edf"])
        kprime <- if ("k'" %in% colnames(s_tab)) as.numeric(s_tab[idx, "k'"]) else if (!is.null(t$k)) as.numeric(t$k) - 1 else as.numeric(t$k)
        ratio <- if (is.finite(kprime) && kprime > 0) edf_val / kprime else NA_real_
        edf_ratios[[rownames(s_tab)[idx]]] <- if (is.finite(ratio)) ratio else NULL
        if (is.finite(ratio) && ratio >= thr) edf_above_ratio <- edf_above_ratio + 1L
      }
    }
  }

  gc_lines <- capture.output(gc_val <- tryCatch(mgcv::gam.check(m, k.rep = 200), error = function(e) structure(list(error = conditionMessage(e)), class = "gamcheck_err")))
  k_index_out <- list()
  if (is.list(gc_val)) {
    if (!is.null(gc_val$k.index)) k_index_out$k_index <- safe_num_vec(gc_val$k.index)
    if (!is.null(gc_val$k)) k_index_out$k <- safe_num_vec(gc_val$k)
    if (!is.null(gc_val$p)) k_index_out$p <- safe_num_vec(gc_val$p)
    if (!is.null(gc_val$error)) k_index_out$error_message <- gc_val$error
  }

  conc_out <- tryCatch({
    cc_rows <- mgcv::concurvity(m, full = TRUE)
    summary_rows <- list()
    if (is.matrix(cc_rows) || is.data.frame(cc_rows)) {
      cc_mat <- as.matrix(cc_rows)
      cn_row <- colnames(cc_mat)
      for (i in seq_len(nrow(cc_mat))) {
        rname <- rownames(cc_mat)[i]
        vals_i <- as.numeric(cc_mat[i, ])
        entry <- list()
        for (j in seq_along(vals_i)) {
          kname <- if (!is.null(cn_row) && nzchar(cn_row[j])) cn_row[j] else paste0("col_", j)
          entry[[kname]] <- if (is.finite(vals_i[j])) vals_i[j] else NULL
        }
        summary_rows[[rname]] <- entry
      }
    }
    cc_pairs <- tryCatch(mgcv::concurvity(m, full = FALSE), error = function(e) NULL)
    matrices_out <- list()
    if (is.list(cc_pairs)) {
      for (nm in names(cc_pairs)) {
        mat <- as.matrix(cc_pairs[[nm]])
        matrices_out[[nm]] <- list(rownames = if (!is.null(rownames(mat))) as.list(rownames(mat)) else list(),
                                   colnames = if (!is.null(colnames(mat))) as.list(colnames(mat)) else list(),
                                   values = mat_to_nested_list(mat))
      }
    }
    # Worst summary row smooth terms only (exclude parametric 'para' entry)
    worst_smooth_max <- NULL
    ws <- summary_rows[["worst"]]
    if (!is.null(ws)) {
      sm_vals <- unlist(lapply(names(ws), function(k) if (k != "para") ws[[k]] else NULL))
      sm_vals <- as.numeric(sm_vals)
      sm_vals <- sm_vals[is.finite(sm_vals)]
      if (length(sm_vals) > 0) worst_smooth_max <- max(sm_vals)
    }
    list(available = TRUE, summary_rows = summary_rows, matrices = matrices_out,
         worst_smooth_term_concurvity_max = worst_smooth_max,
         full_true_structure = "matrix rows=worst/observed/estimate, cols=smooth terms (mgcv >=1.9 convention)")
  }, error = function(e) list(available = FALSE, error_message = conditionMessage(e)))

  r_pear <- stats::residuals(m, type = "pearson")
  n_res <- length(r_pear)
  lag1_acf <- if (n_res >= 4 && stats::sd(r_pear) > 0) stats::cor(r_pear[-n_res], r_pear[-1]) else 0.0

  morans <- NULL
  if (!is.null(req$coord_cols) && length(unlist(req$coord_cols)) >= 2) {
    cc <- unlist(req$coord_cols)[1:2]
    assert_cols(df, cc, "coord_cols")
    xy <- stats::complete.cases(df[, cc, drop = FALSE])
    if (sum(xy) == n_res && n_res >= 5) {
      coords_m <- as.matrix(df[xy, cc, drop = FALSE])
      dmat <- as.matrix(stats::dist(coords_m))
      n_n <- nrow(coords_m)
      w <- matrix(0, n_n, n_n)
      for (i in seq_len(n_n)) {
        ord <- order(dmat[i, ])
        nbrs <- ord[ord != i][1:min(4, n_n - 1)]
        w[i, nbrs] <- 1
      }
      w <- pmax(w, t(w))
      S0 <- sum(w)
      rc <- r_pear - mean(r_pear)
      den <- sum(rc * rc)
      if (S0 > 0 && den > 0) {
        morans <- list(value = (n_n / S0) * sum(w * outer(rc, rc)) / den, expected = -1.0 / (n_n - 1), weights_knn = 4L)
      }
    }
  }

  qr_out <- sim_quantile_residual_summary(m, B = if (is.null(req$simulation_b)) 80 else as.integer(req$simulation_b), seed = 42, observed_y = as.numeric(m$model[[1]]))

  # k doubling bounded rounds
  k_hist <- list()
  rounds <- if (is.null(req$k_doubling_rounds)) 2L else min(2L, as.integer(req$k_doubling_rounds))
  cur_terms <- terms
  for (rd in seq_len(max(0L, rounds))) {
    doubled <- lapply(cur_terms, function(tt) {
      if (!is.null(tt$kind) && tt$kind == "smooth") {
        base_k <- if (!is.null(tt$k)) as.numeric(tt$k) else 10
        new_k <- as.integer(min(ceiling(2 * base_k), floor(nrow(df) / 2) + 2))
        tt$k <- max(4L, new_k)
      }
      tt
    })
    cur_terms <- doubled
    rhs_d <- build_terms_rhs(cur_terms, df, allow_smooth = TRUE)
    fml_d <- stats::as.formula(paste(bt(outcome), "~", rhs_d))
    fit_d <- tryCatch(mgcv::gam(fml_d, family = fam_obj, data = df, method = method), error = function(e) e)
    if (inherits(fit_d, "error")) {
      k_hist[[length(k_hist) + 1L]] <- list(round = rd, error_message = conditionMessage(fit_d))
    } else {
      k_vals <- list()
      for (tt in cur_terms) if (!is.null(tt$kind) && tt$kind == "smooth") k_vals[[length(k_vals) + 1L]] <- as.integer(tt$k)
      k_hist[[length(k_hist) + 1L]] <- list(
        round = rd, k_values = k_vals, dev_explained = summary(fit_d)$dev.expl,
        aic = stats::AIC(fit_d), deviance = stats::deviance(fit_d), n_obs = stats::nobs(fit_d)
      )
    }
  }

  # Partial effect grid for smooth terms (pointwise)
  pe_rows <- list()
  for (t in terms) {
    if (!is.null(t$kind) && t$kind %in% c("smooth", "tensor")) {
      cols_v <- unlist(t$columns %||% c(t$column))
      var_name <- as.character(cols_v[1])
      assert_cols(df, var_name, "partial effect smooth")
      x_vec <- df[[var_name]]
      if (is.numeric(x_vec)) {
        rng <- range(x_vec, na.rm = TRUE)
        if (is.finite(rng[1]) && is.finite(rng[2]) && rng[2] > rng[1]) {
          xgrid <- seq(rng[1], rng[2], length.out = 30)
          newd <- df[rep(1L, length(xgrid)), , drop = FALSE]
          for (c2 in colnames(newd)) {
            if (is.numeric(newd[[c2]])) {
              newd[[c2]] <- stats::median(newd[[c2]], na.rm = TRUE)
            } else if (is.factor(newd[[c2]])) {
              newd[[c2]] <- factor(levels(newd[[c2]])[1], levels = levels(newd[[c2]]))
            }
          }
          newd[[var_name]] <- xgrid
          pr <- stats::predict(m, newdata = newd, type = "terms", se.fit = TRUE)
          fit_mat <- pr$fit
          se_mat <- pr$se.fit
          lbl_hint <- paste0("s(", var_name, ")")
          col_hits <- which(colnames(fit_mat) == lbl_hint)
          if (length(col_hits) == 0) col_hits <- grep(var_name, colnames(fit_mat), fixed = TRUE)
          if (length(col_hits) >= 1) {
            eff_link <- rowSums(fit_mat[, col_hits, drop = FALSE])
            se_link <- sqrt(rowSums(se_mat[, col_hits, drop = FALSE]^2))
            for (g in seq_along(xgrid)) {
              lo_l <- eff_link[g] - 1.96 * se_link[g]
              hi_l <- eff_link[g] + 1.96 * se_link[g]
              pe_rows[[length(pe_rows) + 1L]] <- list(
                term_label = colnames(fit_mat)[col_hits[1]], variable = var_name, x_value = xgrid[g],
                effect_link = eff_link[g], se_link = se_link[g], ci_low_link = lo_l, ci_high_link = hi_l,
                effect_response = as.numeric(fam_obj$linkinv(eff_link[g])),
                ci_low_response = as.numeric(fam_obj$linkinv(lo_l)), ci_high_response = as.numeric(fam_obj$linkinv(hi_l)),
                interval = "pointwise"
              )
            }
          }
        }
      }
    }
  }

  p_tab <- as.data.frame(sm$p.table)
  p_rows <- df_to_records(p_tab)
  pred_new_summary <- NULL
  if (!is.null(req$newdata_csv) && file.exists(req$newdata_csv)) {
    nd <- read.csv(req$newdata_csv, check.names = FALSE, stringsAsFactors = FALSE)
    for (c2 in colnames(nd)) {
      if (is.factor(df[[c2]])) nd[[c2]] <- factor(nd[[c2]], levels = levels(df[[c2]]))
    }
    ptype <- if (!is.null(req$prediction_type)) as.character(req$prediction_type) else "response"
    prn <- stats::predict(m, newdata = nd, type = ptype, se.fit = TRUE)
    pred_new_summary <- list(type = ptype, n_newdata = nrow(nd), predictions_head = safe_num_vec(prn$fit[1:min(20, length(prn$fit))]), se_mean = mean(prn$se.fit, na.rm = TRUE))
  }

  list(
    n_input_rows = n_input,
    n_model_obs = as.integer(stats::nobs(m)),
    formula_rhs_used = rhs,
    smooth_table = s_rows,
    parametric_table = p_rows,
    edf_over_k_ratios = edf_ratios,
    n_smooths_with_edf_ratio_ge_threshold = edf_above_ratio,
    edf_ratio_threshold = thr,
    dev_explained = sm$dev.expl,
    adj_r_squared = sm$r.sq,
    aic = stats::AIC(m),
    method = m$method,
    mgcv_version = as.character(packageVersion("mgcv")),
    gam_check_text_lines = as.list(gc_lines),
    k_check_info = k_index_out,
    concurvity = conc_out,
    residual_lag1_acf_pearson = as.numeric(lag1_acf),
    residual_morans_i = morans,
    quantile_residual_summary = qr_out,
    k_doubling_history = k_hist,
    partial_effects = pe_rows,
    newdata_prediction_summary = pred_new_summary
  )
})
