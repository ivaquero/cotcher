#include "flow_layout.hpp"

#include <algorithm>

#include <QLayoutItem>
#include <QSizePolicy>
#include <QStyle>
#include <QWidget>

namespace layout {

FlowLayout::FlowLayout(QWidget* parent, int margin, int hspacing, int vspacing)
    : QLayout(parent), hspace_(hspacing), vspace_(vspacing) {
    setContentsMargins(margin, margin, margin, margin);
}

FlowLayout::~FlowLayout() {
    QLayoutItem* item;
    while ((item = takeAt(0))) {
        delete item;
    }
}

void FlowLayout::addItem(QLayoutItem* item) {
    items_.append(item);
}

int FlowLayout::count() const {
    return static_cast<int>(items_.size());
}

QLayoutItem* FlowLayout::itemAt(int index) const {
    return items_.value(index);
}

QLayoutItem* FlowLayout::takeAt(int index) {
    if (index >= 0 && index < items_.size()) {
        return items_.takeAt(index);
    }
    return nullptr;
}

Qt::Orientations FlowLayout::expandingDirections() const {
    return {};
}

bool FlowLayout::hasHeightForWidth() const {
    return true;
}

int FlowLayout::heightForWidth(int width) const {
    return doLayout(QRect(0, 0, width, 0), true);
}

void FlowLayout::setGeometry(const QRect& rect) {
    QLayout::setGeometry(rect);
    doLayout(rect, false);
}

QSize FlowLayout::sizeHint() const {
    return minimumSize();
}

QSize FlowLayout::minimumSize() const {
    QSize size;
    for (const QLayoutItem* item : items_) {
        size = size.expandedTo(item->minimumSize());
    }
    int left, top, right, bottom;
    getContentsMargins(&left, &top, &right, &bottom);
    size += QSize(left + right, top + bottom);
    return size;
}

int FlowLayout::horizontalSpacing() const {
    if (hspace_ >= 0) {
        return hspace_;
    }
    return smartSpacing(QStyle::PM_LayoutHorizontalSpacing);
}

int FlowLayout::verticalSpacing() const {
    if (vspace_ >= 0) {
        return vspace_;
    }
    return smartSpacing(QStyle::PM_LayoutVerticalSpacing);
}

int FlowLayout::doLayout(const QRect& rect, bool test_only) const {
    int left, top, right, bottom;
    getContentsMargins(&left, &top, &right, &bottom);
    const QRect effective = rect.adjusted(left, top, -right, -bottom);
    int x = effective.x();
    int y = effective.y();
    int line_height = 0;

    for (QLayoutItem* item : items_) {
        const QWidget* widget = item->widget();
        if (!widget) {
            continue;
        }
        int space_x = horizontalSpacing();
        if (space_x == -1) {
            space_x = widget->style()->layoutSpacing(QSizePolicy::PushButton,
                                                     QSizePolicy::PushButton, Qt::Horizontal);
        }
        int space_y = verticalSpacing();
        if (space_y == -1) {
            space_y = widget->style()->layoutSpacing(QSizePolicy::PushButton,
                                                     QSizePolicy::PushButton, Qt::Vertical);
        }
        int next_x = x + item->sizeHint().width() + space_x;
        if (next_x - space_x > effective.right() && line_height > 0) {
            x = effective.x();
            y = y + line_height + space_y;
            next_x = x + item->sizeHint().width() + space_x;
            line_height = 0;
        }
        if (!test_only) {
            item->setGeometry(QRect(QPoint(x, y), item->sizeHint()));
        }
        x = next_x;
        line_height = std::max(line_height, item->sizeHint().height());
    }
    return y + line_height - rect.y() + bottom;
}

int FlowLayout::smartSpacing(QStyle::PixelMetric pm) const {
    QObject* par = parent();
    if (!par) {
        return -1;
    }
    if (par->isWidgetType()) {
        const auto* widget = static_cast<QWidget*>(par);
        return widget->style()->pixelMetric(pm, nullptr, widget);
    }
    return static_cast<QLayout*>(par)->spacing();
}

}  // namespace layout