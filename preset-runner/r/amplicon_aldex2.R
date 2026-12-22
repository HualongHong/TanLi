.args0 <- commandArgs(trailingOnly = FALSE)
.common0 <- file.path(dirname(sub("^--file=", "", grep("^--file=", .args0, value = TRUE)[1])), "common.R")
source(.common0)

run_r_job(c("ALDEx2", "jsonlite"), function(req, out_dir) {
  if (!requireNamespace("ALDEx2", quietly = TRUE)) stop("ALDEx2 package missing")
  fids <- as.character(unlist(req$feature_ids))
  sids <- as.character(unlist(req$sample_ids))
  nf <- length(fids)
  ns <- length(sids)
  mat <- matrix(unlist(req$counts_matrix), nrow = nf, ncol = ns, byrow = TRUE, dimnames = list(fids, sids))
  if (any(!is.finite(mat)) || any(mat < 0)) stop("ALDEx2 input counts contain non-finite or negative values")
  cond <- as.character(unlist(req$conditions))
  if (length(cond) != ns) stop("conditions length mismatch with sample_ids")
  ulev <- sort(unique(cond))
  if (length(ulev) != 2) stop(paste("ALDEx2 target pairwise contrast requires exactly 2 levels, got", length(ulev)))
  keep_cols <- cond %in% ulev
  mat <- mat[, keep_cols, drop = FALSE]
  cond <- cond[keep_cols]
  mc <- if (is.null(req$mc_samples)) 128L else as.integer(req$mc_samples)
  denom <- if (is.null(req$denom)) "all" else as.character(req$denom)
  seed <- if (is.null(req$random_seed)) 42L else as.integer(req$random_seed)
  set.seed(seed)
  res <- ALDEx2::aldex(mat, conditions = cond, mc.samples = mc, test = "t", paired.test = FALSE, effect = TRUE, include.sample.summary = FALSE, verbose = FALSE, denom = denom)
  rdf <- as.data.frame(res)
  bh_col <- if ("we.eBH" %in% colnames(rdf)) "we.eBH" else if ("glm.eBH" %in% colnames(rdf)) "glm.eBH" else colnames(rdf)[ncol(rdf)]
  eff_col <- if ("effect" %in% colnames(rdf)) "effect" else NA_character_
  raw_p_col <- if ("we.ep" %in% colnames(rdf)) "we.ep" else NA_character_
  rab_cols <- grep("^rab", colnames(rdf), value = TRUE)
  out_rows <- vector("list", nrow(rdf))
  for (i in seq_len(nrow(rdf))) {
    eff <- if (!is.na(eff_col)) as.numeric(rdf[i, eff_col]) else NA_real_
    dir_str <- if (is.finite(eff)) (if (eff > 0) "positive" else if (eff < 0) "negative" else "zero") else "unknown"
    out_rows[[i]] <- list(
      feature_id = rownames(rdf)[i],
      effect = if (is.finite(eff)) eff else NULL,
      direction = dir_str,
      bh_q = as.numeric(rdf[i, bh_col]),
      bh_column_used = bh_col,
      raw_p = if (!is.na(raw_p_col)) as.numeric(rdf[i, raw_p_col]) else NULL,
      rab_col_1 = if (length(rab_cols) >= 1) as.numeric(rdf[i, rab_cols[1]]) else NULL,
      rab_col_2 = if (length(rab_cols) >= 2) as.numeric(rdf[i, rab_cols[2]]) else NULL
    )
  }
  list(
    records = out_rows,
    bh_column_used = bh_col,
    aldex_test = "welch_via_test_t_paired_false",
    aldex_r_test_arg = "t",
    aldex_paired_test_arg = FALSE,
    aldex_denom = denom,
    aldex_mc_samples = mc,
    condition_levels_in_order = list(ulev[1], ulev[2]),
    n_features_in = nrow(mat),
    n_samples_used = ncol(mat),
    aldex2_version = as.character(packageVersion("ALDEx2"))
  )
})
