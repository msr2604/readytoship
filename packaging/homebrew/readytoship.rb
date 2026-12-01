class Readytoship < Formula
  include Language::Python::Virtualenv

  desc "Find what the app stores will refuse in your Android or iOS build"
  homepage "https://github.com/msr2604/readytoship"
  url "https://files.pythonhosted.org/packages/b8/08/154a15fdc68fc89104768754b0450faf0b8c5d7909027effe2f3ddb85d29/readytoship-0.4.1.tar.gz"
  sha256 "86e458410b28d48d4821743e71b3f3ebb6ee0ef2307d3caf259a36b138006ca6"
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
