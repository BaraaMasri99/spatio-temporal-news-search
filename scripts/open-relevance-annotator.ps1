$page = Join-Path $PSScriptRoot '..\evaluation\judgments\relevance_annotator.html'

if (-not (Test-Path -LiteralPath $page -PathType Leaf)) {
    throw "Relevance annotation page not found: $page"
}

Start-Process -FilePath (Resolve-Path -LiteralPath $page).Path
