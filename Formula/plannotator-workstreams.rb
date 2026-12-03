class PlannotatorWorkstreams < Formula
  desc "Launch and coordinate local Plannotator Inbox workstreams"
  homepage "https://github.com/saulshanabrook/skills/tree/main/plannotator-workstreams"
  url "https://github.com/saulshanabrook/skills/archive/78f2c362cd3a88275e0d3efe267226049a4d7de5.tar.gz"
  version "1.3.0"
  sha256 "75431f28b81269bdf2c10e24c6140d980eafb51deca6e7b420c3bbdd8f2809e4"
  revision 1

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
