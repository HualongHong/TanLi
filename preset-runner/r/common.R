options(stringsAsFactors = FALSE, warn = 1)
r_script_dir <- function() {
  cmd <- commandArgs(trailingOnly = FALSE)
  f <- sub("^--file=", "", grep("^--file=", cmd, value = TRUE)[1])
  if (!is.na(f) && nzchar(f)) return(dirname(normalizePath(f)))
  getwd()
}


bt <- function(s) {
  vapply(as.character(s), function(one) {
    if (is.na(one) || !nzchar(one) || grepl("`", one, fixed = TRUE) || grepl("[;\n\r]", one)) {
      stop(paste("Unsafe identifier rejected:", one))
    }
    paste0("`", one, "`")
  }, character(1), USE.NAMES = FALSE)
}

assert_cols <- function(df, cols, label = "column") {
  if (is.null(cols)) return(invisible(TRUE))
  cols <- as.character(cols)
  bad <- setdiff(cols, colnames(df))
  if (length(bad) > 0) {
    stop(paste0("COLUMN_NOT_IN_WHITELIST: ", label, " missing: ", paste(bad, collapse = ", ")))
  }
  invisible(TRUE)
}

pkgs_versions <- function(pkgs) {
  out <- list(R_version = as.character(R.version.string))
  for (p in pkgs) {
    if (requireNamespace(p, quietly = TRUE)) {
      out[[paste0("pkg_", p)]] <- as.character(packageVersion(p))
    }
  }
  out
}

safe_num_vec <- function(x) {
  if (is.null(x)) return(list())
  v <- as.numeric(x)
  v[!is.finite(v)] <- NA_real_
  as.list(v)
}

named_numeric_to_list <- function(x) {
  if (is.null(x) || length(x) == 0) return(list())
  out <- list()
  nms <- names(x)
  for (i in seq_along(x)) {
    key <- if (!is.null(nms) && nzchar(nms[i])) nms[i] else paste0("idx_", i)
    v <- as.numeric(x[i])
    out[[key]] <- if (is.finite(v)) v else NULL
  }
  out
}

df_to_records <- function(df) {
  if (is.null(df) || !is.data.frame(df)) return(list())
  out <- vector("list", nrow(df))
  for (i in seq_len(nrow(df))) {
    row <- list()
    for (col in colnames(df)) {
      val <- df[[col]][i]
      if (is.factor(val)) val <- as.character(val)
      if (is.numeric(val) && !is.finite(val)) val <- NA_real_
      row[[col]] <- val
    }
    if (!is.null(rownames(df)) && nzchar(rownames(df)[i])) row$.rowname <- rownames(df)[i]
    out[[i]] <- row
  }
  out
}

mat_to_nested_list <- function(m) {
  if (is.null(m)) return(list())
  m <- as.matrix(m)
  out <- vector("list", nrow(m))
  for (i in seq_len(nrow(m))) {
    row <- as.numeric(m[i, ])
    row[!is.finite(row)] <- NA_real_
    out[[i]] <- as.list(row)
  }
  out
}

kv_rows_to_matrix <- function(records, col_name, index_col = "key") {
  # Helper unused by default; provided for structured R consumers
  NULL
}

extract_test_pvalue <- function(test_obj) {
  p <- NULL
  for (nm in c("p.value", "p", "pValue")) {
    if (!is.null(test_obj[[nm]]) && length(test_obj[[nm]]) >= 1) {
      p <- as.numeric(test_obj[[nm]][1])
      break
    }
  }
  if (is.null(p) || !is.finite(p)) {
    txt <- paste(capture.output(print(test_obj)), collapse = " ")
    m <- regmatches(txt, regexec("p-?value\\s*[=:]\\s*([0-9.eE+-]+)", txt, ignore.case = TRUE))
    if (length(m[[1]]) >= 2) {
      pv <- suppressWarnings(as.numeric(m[[1]][2]))
      if (is.finite(pv)) p <- pv
    }
  }
  if (is.null(p) || !is.finite(p)) NA_real_ else p
}

sim_quantile_residual_summary <- function(model, B = 100, seed = 42, observed_y = NULL) {
  set.seed(seed)
  out <- list(B = B)
  tryCatch({
    sim_y <- stats::simulate(model, nsim = B, seed = seed)
    sim_mat <- as.matrix(sim_y)
    y_obs <- if (is.null(observed_y)) as.numeric(stats::fitted(model)) * 0 + stats::model.response(model$model) else as.numeric(observed_y)
    if (length(y_obs) != nrow(sim_mat)) {
      y_obs <- as.numeric(model$y)
    }
    n <- length(y_obs)
    u <- numeric(n)
    for (i in seq_len(n)) {
      below <- sum(sim_mat[i, ] < y_obs[i])
      ties <- sum(sim_mat[i, ] == y_obs[i])
      u[i] <- (below + 0.5 * ties + 0.5) / (B + 1)
    }
    ks_p <- suppressWarnings(tryCatch(stats::ks.test(u, "punif")$p.value, error = function(e) NA_real_))
    out$mean_u <- mean(u)
    out$var_u <- stats::var(u)
    out$uniform_expected_var <- 1.0 / 12.0
    out$ks_uniform_p <- if (is.finite(ks_p)) ks_p else NA_real_
    out$n_observations <- n
  }, error = function(e) {
    out$error_message <- conditionMessage(e)
  })
  out
}

build_terms_rhs <- function(terms, df, allow_smooth = FALSE) {
  parts <- character(0)
  for (t in terms) {
    kind <- if (is.null(t$kind)) "main" else t$kind
    cols <- if (!is.null(t$columns)) unlist(t$columns) else if (!is.null(t$column)) c(t$column) else character(0)
    assert_cols(df, cols, "model term")
    if (kind == "main") {
      parts <- c(parts, bt(cols[1]))
    } else if (kind == "interaction") {
      sep <- if (isTRUE(t$full_factorial)) " * " else " : "
      parts <- c(parts, paste(bt(cols), collapse = sep))
    } else if (kind == "offset") {
      parts <- c(parts, paste0("offset(", bt(cols[1]), ")"))
    } else if (kind == "random_intercept" && allow_smooth) {
      parts <- c(parts, paste0("s(", bt(cols[1]), ", bs=\"re\")"))
    } else if (kind == "smooth") {
      if (!allow_smooth) stop("Smooth term requires mgcv target")
      bs <- if (is.null(t$bs)) "tp" else t$bs
      if (!(bs %in% c("tp", "cr", "cs", "ts", "cc", "re", "so", "sos"))) stop(paste("Unsupported bs:", bs))
      args <- c(bt(cols[1]))
      if (!is.null(t$k)) args <- c(args, paste0("k=", as.integer(t$k)))
      args <- c(args, paste0("bs=\"", bs, "\""))
      if (!is.null(t$by) && nzchar(t$by)) {
        assert_cols(df, c(t$by), "smooth by")
        args <- c(args, paste0("by=", bt(t$by)))
      }
      parts <- c(parts, paste0("s(", paste(args, collapse = ", "), ")"))
    } else if (kind %in% c("tensor", "te", "ti")) {
      if (!allow_smooth) stop("Tensor term requires mgcv target")
      fn <- if (kind == "ti") "ti" else "te"
      if (!is.null(t$smooth_type) && t$smooth_type %in% c("te", "ti")) fn <- t$smooth_type
      args <- c(bt(cols))
      if (!is.null(t$k)) args <- c(args, paste0("k=", as.integer(t$k)))
      args <- c(args, paste0("bs=\"cr\""))
      parts <- c(parts, paste0(fn, "(", paste(args, collapse = ", "), ")"))
    } else {
      stop(paste("Unsupported model term kind:", kind))
    }
  }
  if (length(parts) == 0) return("1")
  paste(parts, collapse = " + ")
}

run_r_job <- function(pkgs_for_version, main_fn) {
  args <- commandArgs(trailingOnly = TRUE)
  if (length(args) < 2) {
    stop("Usage: Rscript --vanilla script.R input.json out_dir")
  }
  input_file <- args[1]
  out_dir <- args[2]
  dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
  res_path <- file.path(out_dir, "r_result.json")
  result <- tryCatch({
    if (!requireNamespace("jsonlite", quietly = TRUE)) stop("jsonlite package missing")
    for (p in pkgs_for_version) {
      if (!(p %in% c("stats", "jsonlite"))) {
        suppressPackageStartupMessages(library(p, character.only = TRUE, quietly = TRUE))
      }
    }
    req <- jsonlite::read_json(input_file, simplifyVector = FALSE)
    val <- main_fn(req, out_dir)
    val$r_status <- "ok"
    val$session_info <- pkgs_versions(pkgs_for_version)
    val
  }, error = function(e) {
    calls_vec <- tryCatch(vapply(tail(sys.calls(), 30L), function(cl) substr(paste(deparse(cl), collapse = ""), 1, 220), character(1)), error = function(e3) character(0))
    list(
      r_status = "error",
      error_code = tryCatch(if (!is.null(e$error_code)) e$error_code else "R_EXECUTION_ERROR", error = function(e2) "R_EXECUTION_ERROR"),
      error_message = conditionMessage(e),
      error_calls = as.list(calls_vec),
      session_info = pkgs_versions(pkgs_for_version)
    )
  })
  jsonlite::write_json(result, res_path, auto_unbox = TRUE, na = "null", null = "null", digits = 15)
  quit(save = "no", status = 0)
}
