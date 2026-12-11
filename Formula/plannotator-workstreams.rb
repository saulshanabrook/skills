class PlannotatorWorkstreams < Formula
  desc "Launch and coordinate local Plannotator Inbox workstreams"
  homepage "https://github.com/saulshanabrook/skills/tree/main/plannotator-workstreams"
  url "https://github.com/saulshanabrook/skills/archive/refs/tags/workstreams-v2.0.10.tar.gz"
  version "2.0.10"
  sha256 "4deef1fcb9c7f73b869cc55e8c05d027bfbfc26ec02670ab86a941bd9ae05539"

  depends_on :macos
  depends_on "gh"
  depends_on "uv"

  def install
    cd "plannotator-workstreams" do
      pkgshare.install ".claude-plugin", ".python-version", "README.md", "SKILL.md", "assets", "docs", "hooks",
                       "pyproject.toml", "src", "uv.lock"
    end

    # Provision the managed interpreter and locked environment on first use, in user cache.
    python_version = (pkgshare/".python-version").read.strip
    uv_bin = Formula["uv"].opt_bin
    libexec.mkpath
    (libexec/"workstream-cli").write <<~SH
      #!/bin/sh
      export PATH="#{uv_bin}:#{Formula["gh"].opt_bin}:$PATH"
      export PLANNOTATOR_WORKSTREAMS_SKILL_DIR="#{opt_pkgshare}"
      export PLANNOTATOR_WORKSTREAMS_BIN="#{opt_bin}"
      export PLANNOTATOR_WORKSTREAMS_INSTALLED_ROOT="#{pkgshare}"
      export UV_PROJECT_ENVIRONMENT="${XDG_CACHE_HOME:-$HOME/Library/Caches}/plannotator-workstreams/homebrew/#{pkg_version}"
      exec "#{uv_bin}/uv" run --project "#{pkgshare}" --locked --no-default-groups \\
        --no-editable --managed-python --python "#{python_version}" -- "${0##*/}" "$@"
    SH
    chmod 0755, libexec/"workstream-cli"
    bin.install_symlink libexec/"workstream-cli" => "workstream"
    bin.install_symlink libexec/"workstream-cli" => "workstream-thread"
  end

  def caveats
    <<~EOS
      Install iTerm2 for Workstreams panes and tabs.
        brew install --cask iterm2

      Install Plannotator separately using https://plannotator.ai/.
      Choose agent casks for the hosts you use: codex, claude-code, antigravity-cli.
      Then run `workstream setup`. The first run downloads the managed Python
      interpreter and locked Python dependencies if needed.
    EOS
  end
end
