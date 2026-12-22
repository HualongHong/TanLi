.args0 <- commandArgs(trailingOnly = FALSE)
.common0 <- file.path(dirname(sub("^--file=", "", grep("^--file=", .args0, value = TRUE)[1])), "common.R")
source(.common0)

run_r_job(c("xcms", "MSnbase", "mzR", "BiocParallel", "jsonlite"), function(req, out_dir) {
  if (!requireNamespace("xcms", quietly = TRUE)) stop("xcms missing")
  if (!requireNamespace("MSnbase", quietly = TRUE)) stop("MSnbase missing")
  if (!requireNamespace("BiocParallel", quietly = TRUE)) stop("BiocParallel missing")

  # Deterministic serial execution without passing BPPARAM to methods lacking that argument
  BiocParallel::register(BiocParallel::SerialParam(), default = TRUE)

  files <- as.character(unlist(req$files))
  if (length(files) < 2) stop("Need at least 2 mzML files for untargeted LC-MS preprocessing")
  missing_f <- files[!file.exists(files)]
  if (length(missing_f) > 0) stop(paste("Missing mzML files:", paste(missing_f, collapse = ",")))

  ppm <- as.numeric(req$ppm)
  peakwidth <- as.numeric(unlist(req$peakwidth))
  if (length(peakwidth) != 2) stop("peakwidth must be length 2 numeric vector")
  snthresh <- if (is.null(req$snthresh)) 3.0 else as.numeric(req$snthresh)
  sample_groups <- if (!is.null(req$correspondence_sample_groups)) as.character(unlist(req$correspondence_sample_groups)) else rep("ALL_SAMPLES_GROUP_BLIND", length(files))
  if (length(sample_groups) != length(files)) stop("correspondence_sample_groups length mismatch with files")
  min_fraction <- if (is.null(req$min_fraction)) 0.5 else as.numeric(req$min_fraction)
  n_group_levels <- max(1L, length(unique(sample_groups)))
  min_samples <- max(1L, as.integer(ceiling(min_fraction * n_group_levels)))
  bw <- if (is.null(req$bw)) 5.0 else as.numeric(req$bw)
  adjust_method <- if (is.null(req$adjust_rt_method)) "obiwarp" else as.character(req$adjust_rt_method)

  t0 <- proc.time()[3]
  od <- MSnbase::readMSData(files, msLevel. = 1L, mode = "onDisk")
  n_peaks_per_sample <- function(xobj) {
    cp <- xcms::chromPeaks(xobj)
    out <- integer(length(files))
    if (nrow(cp) > 0 && "sample" %in% colnames(cp)) {
      tab <- table(cp[, "sample"])
      for (k in names(tab)) out[as.integer(k)] <- as.integer(tab[[k]])
    }
    out
  }

  cent_param <- xcms::CentWaveParam(ppm = ppm, peakwidth = peakwidth, snthresh = snthresh)
  x <- xcms::findChromPeaks(od, param = cent_param)
  n_before_rt <- sum(n_peaks_per_sample(x))
  peaks_per_file_before <- n_peaks_per_sample(x)

  obiwarp_applied <- FALSE
  obiwarp_message <- ""
  x_rt <- x
  if (adjust_method == "obiwarp") {
    x_rt_try <- tryCatch(xcms::adjustRtime(x, param = xcms::ObiwarpParam(binSize = 5)), error = function(e) e)
    if (inherits(x_rt_try, "error")) {
      obiwarp_message <- paste("Obiwarp fallback to unadjusted RT:", conditionMessage(x_rt_try))
      x_rt <- x
    } else {
      obiwarp_applied <- TRUE
      obiwarp_message <- "ObiwarpParam(binSize=5) applied successfully"
      x_rt <- x_rt_try
    }
  } else {
    obiwarp_message <- "adjust_rt_method='none' explicitly chosen"
  }

  n_chrom_peaks_rt <- nrow(xcms::chromPeaks(x_rt))
  if (n_chrom_peaks_rt == 0) {
    return(list(
      n_files = as.integer(nfile), n_features = as.integer(0L),
      feature_mz = list(), feature_rt = list(),
      raw_matrix_features_x_samples = list(), filled_matrix_features_x_samples = list(),
      n_nonmissing_raw_cells = as.integer(0L), n_cells_filled_by_xcms_fill = as.integer(0L),
      chrom_peaks_total_before_rt_adjust = as.integer(n_before_rt),
      peaks_per_file = as.list(as.integer(peaks_per_file_before)),
      peak_width_seconds_median_from_peaks = NULL,
      obiwarp_applied = obiwarp_applied, obiwarp_message = paste(obiwarp_message, "zero chrom peaks after findChromPeaks"),
      fill_message = "skipped fillChromPeaks because 0 chromatographic peaks detected (check ppm, peakwidth, snthresh, peak shape)",
      correspondence_sample_groups = as.list(sample_groups), min_samples_used = as.integer(min_samples),
      min_fraction_used = min_fraction, elapsed_s = round(proc.time()[3] - t0, 3),
      xcms_version = as.character(packageVersion("xcms")), mzR_version = as.character(packageVersion("mzR"))
    ))
  }
  pd_param <- xcms::PeakDensityParam(sampleGroups = sample_groups, bw = bw, minFraction = min_fraction, minSamples = min_samples)
  xg <- xcms::groupChromPeaks(x_rt, param = pd_param)
  fdef <- xcms::featureDefinitions(xg)
  cp <- xcms::chromPeaks(xg)
  nf <- nrow(fdef)
  nfile <- length(files)

  build_matrix <- function(cp_mat, fdf) {
    n_f <- nrow(fdf)
    m <- matrix(NA_real_, nrow = n_f, ncol = nfile)
    if (n_f == 0 || nrow(cp_mat) == 0) return(m)
    for (i in seq_len(n_f)) {
      pidx <- fdf$peakidx[[i]]
      pidx <- pidx[!is.na(pidx) & pidx >= 1 & pidx <= nrow(cp_mat)]
      if (length(pidx) == 0) next
      s_cols <- as.integer(cp_mat[pidx, "sample"])
      vals <- as.numeric(cp_mat[pidx, "into"])
      ok <- !is.na(s_cols) & is.finite(vals)
      s_cols <- s_cols[ok]; vals <- vals[ok]
      if (length(s_cols) > 0) {
        agg <- tapply(vals, s_cols, sum)
        m[i, as.integer(names(agg))] <- as.numeric(agg)
      }
    }
    m
  }

  raw_mat <- build_matrix(cp, fdef)
  n_present_raw <- sum(!is.na(raw_mat) & raw_mat > 0)

  fill_msg <- ""
  x_filled <- tryCatch(xcms::fillChromPeaks(xg, param = xcms::FillChromPeaksParam()), error = function(e) e)
  if (inherits(x_filled, "error")) {
    fill_msg <- paste("fillChromPeaks failed:", conditionMessage(x_filled))
    filled_mat <- raw_mat
  } else {
    fdef_f <- xcms::featureDefinitions(x_filled)
    cp_f <- xcms::chromPeaks(x_filled)
    if (nrow(fdef_f) == nf) {
      filled_mat <- build_matrix(cp_f, fdef_f)
    } else {
      # Row alignment by rownames of featureDefinitions if count changed
      filled_mat <- matrix(NA_real_, nrow = nf, ncol = nfile)
      common_ids <- intersect(rownames(fdef), rownames(fdef_f))
      for (fid in common_ids) {
        ii <- match(fid, rownames(fdef))
        jj <- match(fid, rownames(fdef_f))
        # fill from fdef_f row jj mapped via its own cp_f peakidx
        pidx <- fdef_f$peakidx[[jj]]
        pidx <- pidx[!is.na(pidx) & pidx >= 1 & pidx <= nrow(cp_f)]
        if (length(pidx) > 0) {
          s_cols <- as.integer(cp_f[pidx, "sample"])
          vals <- as.numeric(cp_f[pidx, "into"])
          ok <- !is.na(s_cols) & is.finite(vals)
          s_cols <- s_cols[ok]; vals <- vals[ok]
          if (length(s_cols) > 0) {
            agg <- tapply(vals, s_cols, sum)
            filled_mat[ii, as.integer(names(agg))] <- as.numeric(agg)
          }
        }
      }
    }
    fill_msg <- "XCMS FillChromPeaksParam() executed"
  }
  n_filled_added <- sum(is.na(raw_mat) & !is.na(filled_mat) & filled_mat > 0, na.rm = TRUE)

  mzmed <- if ("mzmed" %in% colnames(fdef)) as.numeric(fdef$mzmed) else rep(NA_real_, nf)
  rtmed <- if ("rtmed" %in% colnames(fdef)) as.numeric(fdef$rtmed) else rep(NA_real_, nf)
  mz_col <- if ("mz" %in% colnames(cp)) "mz" else colnames(cp)[1]

  # Compute per-feature mz/RT from peak matrix directly for clean metadata (independent of peakidx indexing edge cases)
  feat_mz <- numeric(nf); feat_rt <- numeric(nf)
  for (i in seq_len(nf)) {
    pidx <- fdef$peakidx[[i]]
    pidx <- pidx[!is.na(pidx) & pidx >= 1 & pidx <= nrow(cp)]
    if (length(pidx) > 0) {
      feat_mz[i] <- median(as.numeric(cp[pidx, "mz"]), na.rm = TRUE)
      feat_rt[i] <- median(as.numeric(cp[pidx, "rt"]), na.rm = TRUE)
    } else {
      feat_mz[i] <- if (i <= length(mzmed) && is.finite(mzmed[i])) mzmed[i] else NA_real_
      feat_rt[i] <- if (i <= length(rtmed) && is.finite(rtmed[i])) rtmed[i] else NA_real_
    }
  }

  list(
    n_files = as.integer(nfile),
    n_features = as.integer(nf),
    feature_mz = as.list(feat_mz),
    feature_rt = as.list(feat_rt),
    raw_matrix_features_x_samples = mat_to_nested_list(raw_mat),
    filled_matrix_features_x_samples = mat_to_nested_list(filled_mat),
    n_nonmissing_raw_cells = as.integer(n_present_raw),
    n_cells_filled_by_xcms_fill = as.integer(n_filled_added),
    chrom_peaks_total_before_rt_adjust = as.integer(n_before_rt),
    peaks_per_file = as.list(as.integer(peaks_per_file_before)),
    peak_width_seconds_median_from_peaks = if (nrow(cp) > 0 && "rtmin" %in% colnames(cp) && "rtmax" %in% colnames(cp)) median(as.numeric(cp[, "rtmax"] - cp[, "rtmin"]), na.rm = TRUE) else NULL,
    obiwarp_applied = obiwarp_applied,
    obiwarp_message = obiwarp_message,
    fill_message = fill_msg,
    correspondence_sample_groups = as.list(sample_groups),
    min_samples_used = as.integer(min_samples),
    min_fraction_used = min_fraction,
    elapsed_s = round(proc.time()[3] - t0, 3),
    xcms_version = as.character(packageVersion("xcms")),
    mzR_version = as.character(packageVersion("mzR"))
  )
})
