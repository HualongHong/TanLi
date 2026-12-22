.args0 <- commandArgs(trailingOnly = FALSE)
.common0 <- file.path(dirname(sub("^--file=", "", grep("^--file=", .args0, value = TRUE)[1])), "common.R")
source(.common0)

run_r_job(c("mzR", "jsonlite"), function(req, out_dir) {
  if (!requireNamespace("mzR", quietly = TRUE)) stop("mzR package missing")
  f <- as.character(req$mzml_path)
  if (!file.exists(f)) stop(paste("mzML file does not exist:", f))
  msf <- mzR::openMSfile(f)
  on.exit(try(mzR::close(msf), silent = TRUE))
  n_scans <- length(msf)
  hd <- mzR::header(msf)
  lv_counts <- list()
  for (lv in sort(unique(hd$msLevel))) {
    lv_counts[[paste0("ms_level_", lv)]] <- as.integer(sum(hd$msLevel == lv, na.rm = TRUE))
  }
  rts <- hd$retentionTime[is.finite(hd$retentionTime)]
  ri <- mzR::runInfo(msf)
  list(
    mzR_n_scans = as.integer(n_scans),
    mzR_ms_level_counts = lv_counts,
    mzR_rt_min = if (length(rts) > 0 && max(rts) > 0) min(rts) else ri$dStartTime,
    mzR_rt_max = if (length(rts) > 0 && max(rts) > 0) max(rts) else ri$dEndTime,
    mzR_runInfo_ms_levels = as.list(as.integer(ri$msLevels)),
    mzR_version = as.character(packageVersion("mzR"))
  )
})
