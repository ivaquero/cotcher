#include "clipboard_monitor.hpp"

#include <algorithm>

#include <QApplication>
#include <QClipboard>

namespace clipboard
{
    namespace
    {

        double monotonic_seconds()
        {
            return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch())
                .count();
        }

    } // namespace

    ClipboardMonitor::ClipboardMonitor(double monitor_interval, QObject *parent)
        : QObject(parent),
          monitor_interval(std::max(50, static_cast<int>(monitor_interval)))
    {
        timer_.setInterval(monitor_interval);
        connect(&timer_, &QTimer::timeout, this, &ClipboardMonitor::poll_clipboard);
    }

    void ClipboardMonitor::start()
    {
        if (auto *clipboard = QApplication::clipboard())
        {
            last_text = clipboard->text().toStdU32String();
        }
        timer_.start();
    }

    void ClipboardMonitor::poll_clipboard()
    {
        auto *clipboard = QApplication::clipboard();
        if (!clipboard)
        {
            return;
        }
        const std::u32string text = clipboard->text().toStdU32String();
        if (text == last_text)
        {
            return;
        }
        last_text = text;
        if (text.empty())
        {
            return;
        }
        if (is_suppressed_text(text))
        {
            return;
        }
        emit text_detected(QString::fromStdU32String(text));
    }

    bool ClipboardMonitor::is_suppressed_text(const std::u32string &text)
    {
        if (suppressed_text.empty())
        {
            return false;
        }
        const bool expired = monotonic_seconds() > suppressed_until;
        const std::u32string armed_text = suppressed_text;
        // Single use, whatever the text: the clipboard has changed once.
        suppressed_text.clear();
        suppressed_until = 0.0;
        return !expired && text == armed_text;
    }

    bool ClipboardMonitor::set_clipboard_text(const std::u32string &text, bool suppress_next_detect)
    {
        if (text.empty())
        {
            return false;
        }
        auto *clipboard = QApplication::clipboard();
        if (!clipboard)
        {
            return false;
        }
        const QString qtext = QString::fromStdU32String(text);
        if (suppress_next_detect)
        {
            const double window_seconds = std::max(1.0, monitor_interval / 1000.0 + 0.2);
            suppressed_text = text;
            suppressed_until = monotonic_seconds() + window_seconds;
            clipboard->setText(qtext);
            // Leave last_text at its old value: the next poll must see a change so
            // it consumes the armed entry.
            return true;
        }
        clipboard->setText(qtext);
        last_text = text;
        return true;
    }

    void ClipboardMonitor::stop()
    {
        timer_.stop();
        suppressed_text.clear();
        suppressed_until = 0.0;
    }

} // namespace clipboard
