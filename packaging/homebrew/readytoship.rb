class Readytoship < Formula
  include Language::Python::Virtualenv

  desc "Find what the app stores will refuse in your Android or iOS build"
  homepage "https://github.com/msr2604/readytoship"
  url "https://files.pythonhosted.org/packages/d8/13/9a849568d8ff596fe3a52f95e2b9f0e1e25ea550e6668f8c77f264147b96/readytoship-0.5.0.tar.gz"
  sha256 "c572130e40d2d8ed2311e39624ddcdda5428ef0dc3b6d3890b1b1d234ffa2daa"
  license "Apache-2.0"

  depends_on "python@3.15"

  def install
    virtualenv_install_with_resources
  end

  test do
    assert_match "readytoship #{version}", shell_output("#{bin}/readytoship --version")
    checks = shell_output("#{bin}/readytoship checks")
    assert_match "target-api", checks
    assert_match "xcode-sdk", checks
  end
end
