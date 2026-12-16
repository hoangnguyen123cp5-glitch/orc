using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;

internal sealed class OcrGui : Form
{
    private readonly TextBox input = new TextBox();
    private readonly TextBox output = new TextBox();
    private readonly TextBox pages = new TextBox();
    private readonly TextBox log = new TextBox();
    private readonly ComboBox model = new ComboBox();
    private readonly ComboBox language = new ComboBox();
    private readonly ComboBox mode = new ComboBox();
    private readonly NumericUpDown dpi = new NumericUpDown();
    private readonly Button run = new Button();
    private readonly CheckBox useLlm = new CheckBox();
    private readonly CheckBox fresh = new CheckBox();
    private readonly TextBox llmEndpoint = new TextBox();
    private readonly TextBox llmModel = new TextBox();
    private readonly TextBox llmKey = new TextBox();
    private static readonly string[] LanguageCodes = { "vie", "eng", "vie+eng", "chi_sim", "chi_tra", "jpn" };
    private static readonly string[] Profiles = { "vie-fast", "vie-quality", "math-local", "math-claude", "math-max" };
    private const int ClaudeModel = 3, ClaudeCodeModel = 4;

    [STAThread]
    private static void Main(string[] arguments)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using (var app = new OcrGui())
        {
            if (arguments.Length == 1 && arguments[0] == "--self-test")
            {
                if (app.model.Items.Count != Profiles.Length || app.mode.Items.Count != 3 || app.language.Items.Count != LanguageCodes.Length)
                    throw new InvalidOperationException("OCR choices are missing.");
                return;
            }
            Application.Run(app);
        }
    }

    private OcrGui()
    {
        Text = "OCR tài liệu PDF";
        Font = new Font("Segoe UI", 10);
        StartPosition = FormStartPosition.CenterScreen;
        MinimumSize = new Size(650, 695);
        ClientSize = new Size(740, 720);
        var grid = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(20), ColumnCount = 3 };
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 120));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 110));
        for (int row = 0; row < 12; row++) grid.RowStyles.Add(new RowStyle(SizeType.Absolute, 38));
        grid.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        Controls.Add(grid);

        AddRow(grid, 0, "PDF nguồn", input, "Chọn PDF", ChooseInput);
        AddRow(grid, 1, "Tệp .txt / .md", output, "Lưu ở…", ChooseOutput);
        model.DropDownStyle = ComboBoxStyle.DropDownList;
        model.Items.AddRange(new object[] { "Tesseract Fast", "Tesseract Best", "Công thức – chạy trên máy", "Công thức – Claude Vision (API)", "Công thức – Claude (gói Pro/Max)" });
        dpi.Minimum = 72;
        dpi.Maximum = 600;
        model.SelectedIndexChanged += delegate
        {
            dpi.Value = model.SelectedIndex == 0 ? 200 : 300;
            bool claude = model.SelectedIndex == ClaudeModel;
            if (claude || model.SelectedIndex == ClaudeCodeModel) useLlm.Checked = false;
            useLlm.Enabled = !claude && model.SelectedIndex != ClaudeCodeModel;
            llmKey.Enabled = claude || useLlm.Checked;
        };
        AddRow(grid, 2, "Mô hình", model);
        language.DropDownStyle = ComboBoxStyle.DropDownList;
        language.Items.AddRange(new object[] { "Tiếng Việt", "Tiếng Anh", "Việt + Anh", "Tiếng Trung giản thể", "Tiếng Trung phồn thể", "Tiếng Nhật" });
        language.SelectedIndex = 0;
        AddRow(grid, 3, "Ngôn ngữ", language);
        mode.DropDownStyle = ComboBoxStyle.DropDownList;
        mode.Items.AddRange(new object[] { "OCR lại từ ảnh", "Ưu tiên lớp chữ có sẵn", "Chỉ đọc lớp chữ có sẵn" });
        mode.SelectedIndex = 0;
        mode.SelectedIndexChanged += delegate { model.Enabled = dpi.Enabled = language.Enabled = mode.SelectedIndex != 2; };
        AddRow(grid, 4, "Chế độ", mode);
        AddRow(grid, 5, "DPI", dpi);
        AddRow(grid, 6, "Dải trang", pages);
        grid.Controls.Add(new Label { Text = "VD: 2,8-12,115", Anchor = AnchorStyles.Left, AutoSize = true }, 2, 6);
        useLlm.Text = "Sửa lỗi OCR bằng LLM";
        useLlm.AutoSize = true;
        useLlm.Anchor = AnchorStyles.Left;
        grid.Controls.Add(useLlm, 1, 7);
        var openFolder = new Button { Text = "Mở thư mục", Dock = DockStyle.Fill };
        openFolder.Click += delegate { OpenOutputFolder(); };
        grid.Controls.Add(openFolder, 2, 7);
        llmEndpoint.Text = "http://127.0.0.1:11434/v1/chat/completions";
        llmKey.UseSystemPasswordChar = true;
        llmEndpoint.Enabled = llmModel.Enabled = llmKey.Enabled = false;
        useLlm.CheckedChanged += delegate
        {
            llmEndpoint.Enabled = llmModel.Enabled = useLlm.Checked;
            llmKey.Enabled = useLlm.Checked || model.SelectedIndex == ClaudeModel;
        };
        model.SelectedIndex = 1;
        AddRow(grid, 8, "API endpoint", llmEndpoint);
        AddRow(grid, 9, "Tên mô hình", llmModel);
        AddRow(grid, 10, "API key", llmKey);
        run.Text = "Chạy OCR";
        run.Dock = DockStyle.Fill;
        run.Click += async delegate { await RunOcr(); };
        grid.Controls.Add(run, 2, 11);
        fresh.Text = "Bỏ kết quả cũ của PDF này, OCR lại từ đầu";
        fresh.AutoSize = true;
        fresh.Anchor = AnchorStyles.Left;
        grid.Controls.Add(fresh, 1, 11);
        log.Multiline = true;
        log.ReadOnly = true;
        log.ScrollBars = ScrollBars.Vertical;
        log.Dock = DockStyle.Fill;
        grid.Controls.Add(log, 0, 12);
        grid.SetColumnSpan(log, 3);
        FormClosing += delegate(object sender, FormClosingEventArgs e) { if (!run.Enabled) e.Cancel = true; };
    }

    private static void AddRow(TableLayoutPanel grid, int row, string label, Control field, string buttonText = null, Action click = null)
    {
        grid.Controls.Add(new Label { Text = label, AutoSize = true, Anchor = AnchorStyles.Left }, 0, row);
        field.Dock = DockStyle.Fill;
        grid.Controls.Add(field, 1, row);
        if (buttonText == null) return;
        var button = new Button { Text = buttonText, Dock = DockStyle.Fill };
        button.Click += delegate { click(); };
        grid.Controls.Add(button, 2, row);
    }

    private void ChooseInput()
    {
        using (var dialog = new OpenFileDialog { Filter = "PDF (*.pdf)|*.pdf" })
        {
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            input.Text = dialog.FileName;
            output.Text = Path.ChangeExtension(dialog.FileName, ".ocr.txt");
        }
    }

    private void ChooseOutput()
    {
        string extension = Path.GetExtension(output.Text).ToLowerInvariant();
        using (var dialog = new SaveFileDialog { Filter = "Văn bản (*.txt)|*.txt|Markdown (*.md)|*.md", FilterIndex = extension == ".md" ? 2 : 1, FileName = output.Text, AddExtension = false, OverwritePrompt = false })
        {
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            string selectedExtension = dialog.FilterIndex == 2 ? ".md" : ".txt";
            string existingExtension = Path.GetExtension(dialog.FileName).ToLowerInvariant();
            output.Text = existingExtension == ".md" || existingExtension == ".txt"
                ? Path.ChangeExtension(dialog.FileName, selectedExtension)
                : dialog.FileName + selectedExtension;
        }
    }

    private static string Quote(string argument)
    {
        return "\"" + Regex.Replace(argument, "(\\\\*)(\"|$)", "$1$1$2").Replace("\"", "\\\"") + "\"";
    }

    private void OpenOutputFolder()
    {
        try
        {
            if (String.IsNullOrWhiteSpace(output.Text))
                throw new InvalidOperationException("Hãy chọn vị trí lưu kết quả trước.");
            string folder = Path.GetDirectoryName(Path.GetFullPath(output.Text));
            if (!Directory.Exists(folder)) throw new DirectoryNotFoundException(folder);
            Process.Start(new ProcessStartInfo(folder) { UseShellExecute = true });
        }
        catch (Exception error) { Append(error.Message); }
    }

    private async Task RunOcr()
    {
        try
        {
            if (!File.Exists(input.Text) || String.IsNullOrWhiteSpace(output.Text))
                throw new InvalidOperationException("Hãy chọn PDF nguồn và tệp văn bản xuất.");
            if (File.Exists(output.Text) &&
                MessageBox.Show(this, "Ghi đè tệp kết quả hiện có?", Text, MessageBoxButtons.YesNo) != DialogResult.Yes) return;
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string python = Path.Combine(root, @"tools\python\python.exe");
            if (!File.Exists(python)) python = "python.exe";
            string arguments = "-X utf8 " + Quote(Path.Combine(root, "run.py")) + " run " + Quote(input.Text) + " --out " + Quote(output.Text)
                + " --profile " + Profiles[model.SelectedIndex] + " --dpi " + (int)dpi.Value
                + " --lang " + LanguageCodes[language.SelectedIndex]
                + " --mode " + new[] { "force", "auto", "text-only" }[mode.SelectedIndex];
            if (!String.IsNullOrWhiteSpace(pages.Text)) arguments += " --pages " + Quote(pages.Text.Trim());
            if (fresh.Checked) arguments += " --fresh";
            string apiKey = null, keyVariable = "OCR_LLM_API_KEY";
            if (model.SelectedIndex == ClaudeModel)
            {
                keyVariable = "ANTHROPIC_API_KEY";
                if (!String.IsNullOrWhiteSpace(llmKey.Text)) apiKey = llmKey.Text.Trim();
                else if (String.IsNullOrEmpty(Environment.GetEnvironmentVariable(keyVariable)))
                    throw new InvalidOperationException("Hãy nhập Anthropic API key (hoặc đặt biến môi trường ANTHROPIC_API_KEY).");
                if (MessageBox.Show(this, "Ảnh các trang sẽ được gửi lên Anthropic API để nhận dạng (có tính phí). Tiếp tục?",
                        Text, MessageBoxButtons.YesNo) != DialogResult.Yes) return;
            }
            else if (model.SelectedIndex == ClaudeCodeModel)
            {
                if (MessageBox.Show(this, "Ảnh các trang sẽ được gửi cho Claude qua Claude Code đang đăng nhập (tính vào hạn mức gói Pro/Max). Tiếp tục?",
                        Text, MessageBoxButtons.YesNo) != DialogResult.Yes) return;
            }
            else if (useLlm.Checked)
            {
                Uri endpoint;
                if (!Uri.TryCreate(llmEndpoint.Text.Trim(), UriKind.Absolute, out endpoint) || String.IsNullOrWhiteSpace(llmModel.Text))
                    throw new InvalidOperationException("Hãy nhập URL API đầy đủ và tên mô hình.");
                arguments += " --llm-endpoint " + Quote(endpoint.AbsoluteUri) + " --llm-model " + Quote(llmModel.Text.Trim());
                if (!endpoint.IsLoopback)
                {
                    if (endpoint.Scheme != Uri.UriSchemeHttps) throw new InvalidOperationException("API từ xa cần HTTPS.");
                    if (MessageBox.Show(this, "Gửi văn bản OCR đến " + endpoint.Host + " để sửa lỗi?", Text, MessageBoxButtons.YesNo) != DialogResult.Yes) return;
                    arguments += " --llm-allow-remote";
                }
                if (!String.IsNullOrWhiteSpace(llmKey.Text)) apiKey = llmKey.Text.Trim();
            }
            run.Enabled = false;
            log.Clear();
            Append("Tệp kết quả: " + Path.GetFullPath(output.Text));
            int exitCode = await Task.Run(() => Execute(python, arguments, keyVariable, apiKey));
            Append(exitCode == 0 ? "Hoàn tất." : "Có lỗi trong quá trình xử lý. Xem chi tiết phía trên.");
        }
        catch (Exception error) { Append(error.Message); }
        finally { run.Enabled = true; }
    }

    private int Execute(string python, string arguments, string keyVariable, string apiKey)
    {
        var info = new ProcessStartInfo(python, arguments)
        {
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        if (apiKey != null) info.EnvironmentVariables[keyVariable] = apiKey;
        using (var process = new Process { StartInfo = info })
        {
            DataReceivedEventHandler receive = delegate(object sender, DataReceivedEventArgs e)
            {
                if (e.Data != null) BeginInvoke((Action)(() => Append(e.Data)));
            };
            process.OutputDataReceived += receive;
            var warnings = new HashSet<string>();
            process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
            {
                if (e.Data != null && e.Data.StartsWith("Warning: Parameter not found: ", StringComparison.Ordinal))
                {
                    if (!warnings.Add(e.Data)) return;
                }
                receive(sender, e);
            };
            process.Start();
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            process.WaitForExit();
            return process.ExitCode;
        }
    }

    private void Append(string message) { log.AppendText(message + Environment.NewLine); }
}
