class Ldiag < Formula
  desc "Checks what's slowing down, heating up, or filling up your Linux machine"
  homepage "https://github.com/itsadityapidurkar/ldiag"
  url "https://github.com/itsadityapidurkar/ldiag/archive/refs/tags/v0.1.0.tar.gz"
  sha256 "16b6a0c2915b814cb1e0edd19e51e8115d379a331c34e6b5e0bc9f84277fa663"
  license "MIT"

  depends_on "python@3.12"
  depends_on :linux

  def install
    libexec.install "ldiag", "ldiag-bin"
    chmod 0755, libexec/"ldiag-bin"
    bin.install_symlink libexec/"ldiag-bin" => "ldiag"
  end

  test do
    assert_match "ldiag 0.1.0", shell_output("#{bin}/ldiag --version")
  end
end
