.args0 <- commandArgs(trailingOnly = FALSE)
.common0 <- file.path(dirname(sub("^--file=", "", grep("^--file=", .args0, value = TRUE)[1])), "common.R")
source(.common0)

run_r_job(c("vegan", "jsonlite"), function(req, out_dir) {
  if (!requireNamespace("vegan", quietly = TRUE)) stop("vegan package missing")
  ids <- as.character(unlist(req$ids))
  n <- length(ids)
  dm <- matrix(unlist(req$dist_matrix), nrow = n, byrow = TRUE, dimnames = list(ids, ids))
  meta <- read.csv(req$metadata_csv, sep = "\t", comment.char = "#", check.names = FALSE, stringsAsFactors = FALSE, fileEncoding = "UTF-8")
  assert_cols(meta, c("sample-id"), "metadata sample-id")
  perms <- if (is.null(req$permutations)) 99L else as.integer(req$permutations)

  mpos <- match(ids, meta[["sample-id"]])
  keep <- !is.na(mpos)
  if (sum(keep) < 3) {
    return(list(
      not_evaluable = TRUE, reason_code = "INSUFFICIENT_SHARED_SAMPLES_FOR_VEGAN",
      shared_samples = sum(keep)
    ))
  }
  mat_sub <- dm[keep, keep, drop = FALSE]
  meta_sub <- meta[mpos[keep], , drop = FALSE]
  d_sub <- stats::as.dist(mat_sub)

  adonis_out <- NULL
  fterms <- if (is.null(req$formula_terms)) character(0) else unlist(req$formula_terms)
  if (length(fterms) >= 1) {
    assert_cols(meta_sub, fterms, "adonis2 formula_terms")
    for (tc in fterms) meta_sub[[tc]] <- factor(meta_sub[[tc]])
    fml <- stats::as.formula(paste("d_sub ~", paste(bt(fterms), collapse = " + ")))
    strata_vec <- NULL
    if (!is.null(req$strata_column) && nzchar(as.character(req$strata_column))) {
      assert_cols(meta_sub, c(req$strata_column), "strata_column")
      strata_vec <- meta_sub[[req$strata_column]]
    }
    atab <- vegan::adonis2(fml, data = meta_sub, permutations = perms, strata = strata_vec)
    tdf <- as.data.frame(atab)
    pcol <- grep("^Pr", colnames(tdf), value = TRUE)
    r2_named <- list()
    p_named <- list()
    rn <- rownames(tdf)
    for (i in seq_len(nrow(tdf))) {
      r2_named[[rn[i]]] <- if (is.finite(tdf$R2[i])) tdf$R2[i] else NULL
      if (length(pcol) >= 1) {
        pv <- as.numeric(tdf[i, pcol[1]])
        p_named[[rn[i]]] <- if (is.finite(pv)) pv else NULL
      }
    }
    term_rows <- df_to_records(tdf)
    term_rows <- lapply(seq_along(term_rows), function(i) { term_rows[[i]]$term <- rn[i]; term_rows[[i]] })
    adonis_out <- list(
      formula_rhs = paste(fterms, collapse = " + "),
      r2_by_term = r2_named, p_by_term = p_named, table_rows = term_rows
    )
  }

  permdisp_out <- NULL
  gcol <- if (!is.null(req$group_column)) as.character(req$group_column) else ""
  if (nzchar(gcol)) {
    assert_cols(meta_sub, c(gcol), "group_column")
    gf <- factor(meta_sub[[gcol]])
    if (length(unique(gf)) >= 2 && all(table(gf) >= 2)) {
      bd <- vegan::betadisper(d_sub, group = gf)
      pt <- vegan::permutest(bd, permutations = perms)
      ptab <- as.data.frame(pt$tab)
      pcol2 <- grep("Pr", colnames(ptab), value = TRUE)
      fcol <- grep("^F$|F.value|F", colnames(ptab), value = TRUE)
      cent_means <- tapply(bd$distances, gf, mean)
      permdisp_out <- list(
        permdisp_p = if (length(pcol2) >= 1) as.numeric(ptab[1, pcol2[1]]) else NA_real_,
        betadisper_F = if (length(fcol) >= 1) as.numeric(ptab[1, fcol[1]]) else NA_real_,
        group_centroid_distances_mean = named_numeric_to_list(cent_means),
        permutations = perms,
        note_zh = "vegan::betadisper + permutest（组内离散度同质性检验）"
      )
    } else {
      permdisp_out <- list(not_evaluable = TRUE, reason_code = "INSUFFICIENT_GROUP_LEVELS_FOR_BETADISPER", group_counts = named_numeric_to_list(table(gf)))
    }
  }

  list(
    not_evaluable = FALSE,
    shared_samples = as.integer(sum(keep)),
    dropped_for_missing_metadata = ids[!keep],
    adonis2 = adonis_out,
    betadisper = permdisp_out,
    vegan_version = as.character(packageVersion("vegan"))
  )
})
