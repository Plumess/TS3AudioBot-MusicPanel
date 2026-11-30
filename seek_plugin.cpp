#include <QAbstractTextDocumentLayout>
#include <QAction>
#include <QApplication>
#include <QBuffer>
#include <QButtonGroup>
#include <QClipboard>
#include <QComboBox>
#include <QDesktopServices>
#include <QElapsedTimer>
#include <QGridLayout>
#include <QHash>
#include <QHBoxLayout>
#include <QImageReader>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QMenu>
#include <QMouseEvent>
#include <QtNetwork/QNetworkAccessManager>
#include <QtNetwork/QNetworkReply>
#include <QtNetwork/QSslError>
#include <QPainter>
#include <QPainterPath>
#include <QPointer>
#include <QPushButton>
#include <QResizeEvent>
#include <QScrollArea>
#include <QScrollBar>
#include <QSignalBlocker>
#include <QSizePolicy>
#include <QSlider>
#include <QStyle>
#include <QStyleOptionButton>
#include <QStyleOptionSlider>
#include <QStylePainter>
#include <QTextBrowser>
#include <QTextDocument>
#include <QThread>
#include <QTimer>
#include <QUuid>
#include <QUrl>
#include <QUrlQuery>
#include <QVBoxLayout>
#include <QVector>
#include <QtMath>
#include <algorithm>
#include <initializer_list>
#include <utility>

#include "ts3_functions.h"
#include "plugin.h"
#include "teamspeak/public_errors.h"
#include "teamspeak/public_rare_definitions.h"

namespace {
TS3Functions sdk{};
QByteArray pluginId;
constexpr int PollMs = 5000;
constexpr int RequestMs = 3500;
// 机器人对状态、待播和歌词共用 250 ms 限流，留出定时器与传输余量。
constexpr int ReadSpacingMs = 325;
constexpr int PlayerMaxWidth = 660;
constexpr char Protocol[] = "ms4 ";

enum class Request { None, Discover, Join, State, Seek, Action, Lyrics, Queue, Details };

struct LiveSession {
    uint64 connection;
    anyID bot;
    QByteArray ticket;
    quint64 sequence = 0;
};

struct PlaybackVersion {
    QByteArray track;
    QByteArray revision;

    bool valid() const { return track.size() == 32 && revision.size() == 32; }
};

QByteArray clientUid(uint64 connection, anyID client)
{
    char* result = nullptr;
    if (sdk.getClientVariableAsString(connection, client, CLIENT_UNIQUE_IDENTIFIER, &result) != ERROR_ok)
        return {};
    const QByteArray uid(result);
    sdk.freeMemory(result);
    return uid;
}

QString timestamp(int seconds)
{
    return QStringLiteral("%1:%2")
        .arg(seconds / 60, 2, 10, QLatin1Char('0')).arg(seconds % 60, 2, 10, QLatin1Char('0'));
}

struct LinkHint {
    QByteArray source;
    bool collection = false;
    bool song = false;
};

LinkHint linkHint(const QUrl& url)
{
    if (!url.isValid() || url.scheme() != "https" || !url.userInfo().isEmpty() ||
        url.port(443) != 443 || url.toEncoded().size() > 380)
        return {};
    const auto host = url.host();
    if (host == "music.163.com") {
        const auto music = url.fragment().startsWith('/') ? QUrl(url.fragment()) : url;
        auto path = music.path();
        while (path.endsWith('/')) path.chop(1);
        const auto id = QUrlQuery(music).queryItemValue(QStringLiteral("id")).toLatin1();
        if (id.isEmpty() || id.size() > 20 || id.startsWith('0') ||
            std::any_of(id.begin(), id.end(), [](char c) { return c < '0' || c > '9'; }))
            return {};
        if (path == "/song")
            return {"yun", false, true};
        if (path == "/playlist" || path == "/album")
            return {"yun", true, false};
    }
    const auto path = url.path().toLower();
    const bool main = host == "www.bilibili.com" || host == "bilibili.com";
    if ((main || host == "m.bilibili.com") && path.startsWith("/video/"))
        return {"bili", false, true};
    if (host == "b23.tv" && path.size() > 1)
        return {"bili", false, false};
    if ((main && (path.startsWith("/list/") || path.startsWith("/medialist/detail/ml") ||
        path.startsWith("/medialist/play/"))) || (host == "space.bilibili.com" &&
        (path.contains("/favlist") || path.contains("/lists/") || path.contains("/channel/"))))
        return {"bili", true, false};
    return {};
}

enum class Glyph { Music, Previous, Play, Pause, Next, AddNext, Lyrics, Volume, Shuffle, Yun, Bili, External };

QIcon playerIcon(Glyph glyph, const QColor& color)
{
    QPixmap pixmap(36, 36);
    pixmap.setDevicePixelRatio(2);
    pixmap.fill(Qt::transparent);
    QPainter painter(&pixmap);
    painter.setRenderHint(QPainter::Antialiasing);
    painter.scale(.75, .75);
    painter.setPen(QPen(color, 1.75, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    if (glyph == Glyph::Music) {
        QPainterPath notes;
        notes.moveTo(9, 18);
        notes.lineTo(9, 5);
        notes.lineTo(21, 3);
        notes.lineTo(21, 16);
        painter.drawPath(notes);
        painter.drawEllipse(QRectF(3, 16, 6, 4));
        painter.drawEllipse(QRectF(15, 14, 6, 4));
    } else if (glyph == Glyph::Yun) {
        QPainterPath swirl;
        swirl.moveTo(12, 11);
        swirl.cubicTo(8, 8, 6, 14, 10, 16);
        swirl.cubicTo(15, 19, 19, 14, 16, 9);
        swirl.cubicTo(13, 4, 4, 6, 3, 13);
        swirl.cubicTo(2, 22, 18, 24, 21, 13);
        swirl.cubicTo(22, 9, 19, 6, 16, 5);
        swirl.lineTo(16, 2);
        swirl.lineTo(21, 4);
        painter.drawPath(swirl);
    } else if (glyph == Glyph::Bili) {
        painter.drawRoundedRect(QRectF(3, 8, 18, 13), 3, 3);
        painter.drawLine(QPointF(7, 3), QPointF(11, 7));
        painter.drawLine(QPointF(17, 3), QPointF(13, 7));
        painter.drawLine(QPointF(7, 14), QPointF(9, 13));
        painter.drawLine(QPointF(15, 13), QPointF(17, 14));
    } else if (glyph == Glyph::External) {
        painter.drawLine(QPointF(13, 4), QPointF(20, 4));
        painter.drawLine(QPointF(20, 4), QPointF(20, 11));
        painter.drawLine(QPointF(20, 4), QPointF(11, 13));
        QPainterPath frame;
        frame.moveTo(9, 6);
        frame.lineTo(5, 6);
        frame.lineTo(5, 19);
        frame.lineTo(18, 19);
        frame.lineTo(18, 15);
        painter.drawPath(frame);
    } else if (glyph == Glyph::AddNext) {
        for (int y : {6, 12, 18})
            painter.drawLine(QPointF(3, y), QPointF(11, y));
        painter.drawLine(QPointF(17, 8), QPointF(17, 16));
        painter.drawLine(QPointF(13, 12), QPointF(21, 12));
    } else if (glyph == Glyph::Volume) {
        const QPointF speaker[] = {{3, 9}, {7, 9}, {12, 5}, {12, 19}, {7, 15}, {3, 15}};
        painter.drawPolygon(speaker, 6);
        painter.drawArc(QRectF(8, 8, 10, 8), -45 * 16, 90 * 16);
        painter.drawArc(QRectF(8, 4, 14, 16), -45 * 16, 90 * 16);
    } else if (glyph == Glyph::Shuffle) {
        QPainterPath paths;
        paths.moveTo(3, 5);
        paths.cubicTo(11, 5, 12, 19, 20, 19);
        paths.moveTo(3, 19);
        paths.cubicTo(11, 19, 12, 5, 20, 5);
        painter.drawPath(paths);
        for (int y : {5, 19}) {
            painter.drawLine(QPointF(17, y - 3), QPointF(20, y));
            painter.drawLine(QPointF(20, y), QPointF(17, y + 3));
        }
    } else if (glyph == Glyph::Lyrics) {
        painter.drawRoundedRect(QRectF(3, 5, 18, 14), 2, 2);
        painter.drawLine(QPointF(7, 10), QPointF(12, 10));
        painter.drawLine(QPointF(7, 14), QPointF(10, 14));
        painter.drawLine(QPointF(14, 14), QPointF(17, 14));
    } else if (glyph == Glyph::Pause) {
        painter.drawLine(QPointF(9, 6), QPointF(9, 18));
        painter.drawLine(QPointF(15, 6), QPointF(15, 18));
    } else {
        if (glyph == Glyph::Previous || glyph == Glyph::Next) {
            const bool previous = glyph == Glyph::Previous;
            const int x = previous ? 5 : 19;
            painter.drawLine(QPointF(x, 5), QPointF(x, 19));
            if (previous) {
                painter.translate(24, 0);
                painter.scale(-1, 1);
            }
        }
        QPainterPath triangle;
        triangle.moveTo(glyph == Glyph::Play ? 8 : 7, 5.5);
        triangle.lineTo(glyph == Glyph::Play ? 18 : 16.5, 12);
        triangle.lineTo(glyph == Glyph::Play ? 8 : 7, 18.5);
        triangle.closeSubpath();
        painter.drawPath(triangle);
    }
    painter.end();
    return QIcon(pixmap);
}

QString playerStyle(bool dark)
{
    QString style = QStringLiteral(R"(
#MusicSeekPanel, #MusicSeekPanel > #qt_scrollarea_viewport, #playerContent {
    background: @base; color: @text;
}
#playerControls QLabel { color: @text; background: transparent; }
#playerControls QLabel[muted="true"] { color: @muted; }
#playerControls QLabel[sourceTag="true"] { color: @accent; }
#playerControls QLabel#cover { background: @soft; border-radius: 6px; }
#playerControls QWidget[rule="true"] { background: @line; }
#playerControls QPushButton, #playerControls QComboBox {
    background: transparent; color: @text; border: 1px solid transparent; border-radius: 5px;
    min-height: 22px; padding: 1px 7px;
}
#playerControls QPushButton:hover,
#playerControls QComboBox:hover { background: @hover; }
#playerControls QPushButton:focus,
#playerControls QComboBox:focus { border-color: @accent; }
#playerControls QPushButton:disabled, #playerControls QComboBox:disabled { color: @muted; background: transparent; }
#playerControls QPushButton[transport="true"] { padding: 0; min-height: 30px; border-color: @line; }
#playerControls QPushButton#sourceLink { min-height: 26px; }
#playerControls QPushButton#sourceLink::menu-indicator { image: none; }
#playerControls QPushButton#pause, #playerControls QPushButton#play { background: @soft; color: @accent; }
#playerControls QPushButton#pause:hover, #playerControls QPushButton#play:hover { background: @hover; }
#playerControls QPushButton#pause:disabled, #playerControls QPushButton#play:disabled {
    background: transparent; color: @muted;
}
#playerControls QWidget#sourcePicker, #playerControls QComboBox { background: @field; border: 1px solid @line; border-radius: 5px; }
#playerControls QPushButton[segment="true"]:hover { background: @hover; }
#playerControls QPushButton[segment="true"]:checked { background: @soft; color: @accent; }
#playerControls QPushButton[requestAction="true"] { padding: 0 8px; min-height: 24px; }
#playerControls QPushButton#lyrics:checked { background: @soft; color: @accent; }
#playerControls QPushButton[disclosure="true"] { text-align: left; padding: 3px 24px 3px 1px; }
#playerControls QPushButton[secondary="true"] { border-color: @line; }
#playerControls QPushButton#originalInfo { color: @muted; }
#playerControls QWidget#playerLyrics { background: @field; border-radius: 5px; }
#playerControls QComboBox { padding-right: 19px; }
#playerControls QComboBox::drop-down { width: 18px; border: 0; }
#playerControls QComboBox::down-arrow { image: none; }
#playerControls QLineEdit {
    background: @field; color: @text; border: 1px solid @line; border-radius: 5px; padding: 4px;
}
#playerControls QLineEdit:focus { border-color: @accent; }
#playerControls QSlider { min-height: 18px; background: transparent; }
#MusicSeekPanel > #qt_scrollarea_vcontainer > QScrollBar { width: 10px; background: @base; margin: 2px 1px; }
#MusicSeekPanel > #qt_scrollarea_vcontainer > QScrollBar::handle { background: @line; min-height: 26px; border-radius: 4px; }
#MusicSeekPanel > #qt_scrollarea_vcontainer > QScrollBar::handle:hover { background: @muted; }
#MusicSeekPanel > #qt_scrollarea_vcontainer > QScrollBar::add-line, #MusicSeekPanel > #qt_scrollarea_vcontainer > QScrollBar::sub-line { height: 0; }
#MusicSeekPanel > #qt_scrollarea_vcontainer > QScrollBar::add-page, #MusicSeekPanel > #qt_scrollarea_vcontainer > QScrollBar::sub-page { background: transparent; }
)");
    style.replace("@base", dark ? "#20252b" : "#f9fafb");
    style.replace("@text", dark ? "#e6eaef" : "#202934");
    style.replace("@muted", dark ? "#a2afbc" : "#5d6b78");
    style.replace("@line", dark ? "#3c4751" : "#d9e0e7");
    style.replace("@hover", dark ? "#334252" : "#e6ecf4");
    style.replace("@soft", dark ? "#283e54" : "#e4eefc");
    style.replace("@accent", dark ? "#9dc5ff" : "#2259a3");
    style.replace("@field", dark ? "#262f38" : "#ffffff");
    return style;
}

void addRule(QVBoxLayout* layout)
{
    auto* rule = new QWidget(layout->parentWidget());
    rule->setProperty("rule", true);
    rule->setAttribute(Qt::WA_StyledBackground);
    rule->setFixedHeight(1);
    layout->addWidget(rule);
}

class PlaybackBar final : public QLayout {
public:
    PlaybackBar() { setContentsMargins(0, 0, 0, 0); setSpacing(8); }
    ~PlaybackBar() override { while (!items.isEmpty()) delete items.takeLast(); }

    void addItem(QLayoutItem* item) override { items.append(item); invalidate(); }
    int count() const override { return items.size(); }
    QLayoutItem* itemAt(int i) const override { return items.value(i); }
    QLayoutItem* takeAt(int i) override { return i >= 0 && i < count() ? items.takeAt(i) : nullptr; }
    Qt::Orientations expandingDirections() const override { return Qt::Horizontal; }
    bool hasHeightForWidth() const override { return true; }
    int heightForWidth(int width) const override { return arrange(QRect(0, 0, width, 0), false); }
    int minimumHeightForWidth(int width) const override { return heightForWidth(width); }

    QSize minimumSize() const override
    {
        QSize size(0, 0);
        for (auto* item : items)
            size = size.expandedTo(item->minimumSize());
        return size;
    }

    QSize sizeHint() const override
    {
        int width = 0;
        for (auto* item : items)
            width += item->sizeHint().width();
        width += qMax(0, count() - 1) * spacing();
        return QSize(width, heightForWidth(width));
    }

    void setGeometry(const QRect& rect) override
    {
        QLayout::setGeometry(rect);
        arrange(rect, true);
    }

private:
    int arrange(const QRect& area, bool apply) const
    {
        int rowHeight = 0;
        for (auto* item : items)
            rowHeight = qMax(rowHeight, item->sizeHint().height());
        int x = 0, y = 0;
        for (int i = 0; i < count(); ++i) {
            auto* item = items[i];
            const int w = qMin(area.width(), item->sizeHint().width());
            if (x && x + w > area.width()) {
                x = 0;
                y += rowHeight + spacing() / 2;
            }
            // 音量与播放控件同排时靠右，独占一行时靠左。
            const int offset = i == count() - 1 && x ? area.width() - w : x;
            if (apply) {
                const auto direction = parentWidget()->layoutDirection();
                item->setGeometry(QStyle::visualRect(direction, area,
                    QRect(area.x() + offset, area.y() + y, w, rowHeight)));
            }
            x += w + spacing();
        }
        return y + rowHeight;
    }

    QList<QLayoutItem*> items;
};

class ModeBox final : public QComboBox {
public:
    ModeBox(QWidget* parent, const QColor& ink, const QColor& muted)
        : QComboBox(parent), ink(ink), muted(muted) {}

protected:
    void paintEvent(QPaintEvent* event) override
    {
        QComboBox::paintEvent(event);
        QPainter painter(this);
        painter.setRenderHint(QPainter::Antialiasing);
        painter.setPen(QPen(isEnabled() ? ink : muted, 1.25, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        const qreal x = layoutDirection() == Qt::RightToLeft ? 10 : width() - 10;
        const qreal y = height() / 2.0;
        const QPointF points[] = {{x - 3, y - 1.5}, {x, y + 1.5}, {x + 3, y - 1.5}};
        painter.drawPolyline(points, 3);
    }

private:
    QColor ink, muted;
};

class DisclosureButton final : public QPushButton {
public:
    DisclosureButton(const QString& label, QWidget* parent, const QColor& ink) : QPushButton(label, parent), ink(ink)
    {
        setCheckable(true);
        setProperty("disclosure", true);
    }

protected:
    void paintEvent(QPaintEvent* event) override
    {
        QPushButton::paintEvent(event);
        QPainter painter(this);
        painter.setRenderHint(QPainter::Antialiasing);
        painter.setPen(QPen(ink, 1.25, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        const qreal x = layoutDirection() == Qt::RightToLeft ? 10 : width() - 10;
        const qreal y = height() / 2.0;
        const qreal slope = isChecked() ? -1.75 : 1.75;
        const QPointF points[] = {{x - 3.5, y - slope}, {x, y + slope}, {x + 3.5, y - slope}};
        painter.drawPolyline(points, 3);
    }

private:
    QColor ink;
};

class CompactAction final : public QPushButton {
public:
    CompactAction(const QIcon& icon, const QString& label, QWidget* parent) : QPushButton(icon, label, parent)
    {
        setSizePolicy(QSizePolicy::Preferred, QSizePolicy::Fixed);
        setAccessibleName(label);
        setToolTip(label);
        setProperty("secondary", true);
    }

    QSize minimumSizeHint() const override
    {
        return QSize(iconSize().width() + 16, QPushButton::minimumSizeHint().height());
    }

protected:
    void paintEvent(QPaintEvent*) override
    {
        QStyleOptionButton option;
        initStyleOption(&option);
        if (width() < sizeHint().width())
            option.text.clear();
        QStylePainter painter(this);
        painter.drawControl(QStyle::CE_PushButton, option);
    }
};

class RequestSection final : public QWidget {
public:
    using QWidget::QWidget;

    void setResponsiveButtons(std::initializer_list<QPushButton*> buttons)
    {
        for (auto* button : buttons)
            responsive.push_back({button, button->text()});
        fitButtons();
    }

protected:
    void resizeEvent(QResizeEvent* event) override
    {
        QWidget::resizeEvent(event);
        fitButtons();
    }

private:
    void fitButtons()
    {
        for (const auto& item : responsive) {
            const auto label = width() < 350 ? QString{} : item.second;
            if (item.first->text() != label)
                item.first->setText(label);
        }
    }

    QVector<QPair<QPushButton*, QString>> responsive;
};

class SeekSlider final : public QSlider {
public:
    SeekSlider(QWidget* parent, const QColor& active, const QColor& rail, const QColor& surface, int preferredWidth = 0)
        : QSlider(Qt::Horizontal, parent), active(active), rail(rail), surface(surface), preferredWidth(preferredWidth) {}

    QSize sizeHint() const override
    {
        auto size = QSlider::sizeHint();
        if (preferredWidth)
            size.setWidth(preferredWidth);
        return size;
    }

    void blockInput(bool block) { inputBlocked = block; }

protected:
    void paintEvent(QPaintEvent*) override
    {
        QStyleOptionSlider option;
        initStyleOption(&option);
        const int end = pad + span();
        const int start = option.upsideDown ? end : pad;
        const qreal y = height() / 2.0;
        const int x = pad + QStyle::sliderPositionFromValue(minimum(), maximum(), sliderPosition(), span(), option.upsideDown);
        QPainter painter(this);
        painter.setRenderHint(QPainter::Antialiasing);
        painter.setPen(QPen(rail, 4, Qt::SolidLine, Qt::RoundCap));
        painter.drawLine(QPointF(pad, y), QPointF(end, y));
        const auto color = isEnabled() ? active : rail;
        if (isEnabled() && start != x) {
            painter.setPen(QPen(color, 4, Qt::SolidLine, Qt::RoundCap));
            painter.drawLine(QPointF(start, y), QPointF(x, y));
        }
        painter.setPen(QPen(color, hasFocus() && isEnabled() ? 2 : 1.25));
        painter.setBrush(surface);
        painter.drawEllipse(QPointF(x, y), 4.5, 4.5);
    }

    void mousePressEvent(QMouseEvent* event) override
    {
        if (inputBlocked) {
            event->accept();
            return;
        }
        if (event->button() != Qt::LeftButton) {
            event->ignore();
            return;
        }
        setSliderDown(true);
        preview(event->pos().x());
        event->accept();
    }

    void mouseMoveEvent(QMouseEvent* event) override
    {
        if (!inputBlocked && isSliderDown())
            preview(event->pos().x());
    }

    void mouseReleaseEvent(QMouseEvent* event) override
    {
        if (event->button() == Qt::LeftButton && isSliderDown()) {
            if (!inputBlocked)
                preview(event->pos().x());
            setSliderDown(false);
            event->accept();
        }
    }

    void keyPressEvent(QKeyEvent* event) override
    {
        if (inputBlocked) {
            switch (event->key()) {
            case Qt::Key_Left:
            case Qt::Key_Right:
            case Qt::Key_Up:
            case Qt::Key_Down:
            case Qt::Key_Home:
            case Qt::Key_End:
            case Qt::Key_PageUp:
            case Qt::Key_PageDown:
                event->accept();
                return;
            }
        }
        QSlider::keyPressEvent(event);
    }

    void wheelEvent(QWheelEvent* event) override { event->ignore(); }

private:
    static constexpr int pad = 6;
    int span() const { return qMax(1, width() - 2 * pad); }

    void preview(int x)
    {
        QStyleOptionSlider option;
        initStyleOption(&option);
        setSliderPosition(QStyle::sliderValueFromPosition(minimum(), maximum(), x - pad, span(), option.upsideDown));
    }

    QColor active, rail, surface;
    int preferredWidth;
    bool inputBlocked = false;
};

class SeekControl final : public QObject {
public:
    SeekControl()
    {
        discovery.setSingleShot(true);
        discovery.setInterval(250);
        timeout.setSingleShot(true);
        seekRefresh.setSingleShot(true);
        lyricLoad.setSingleShot(true);
        queueLoad.setSingleShot(true);
        detailsLoad.setSingleShot(true);
        infoResize.setSingleShot(true);
        poll.setInterval(PollMs);
        clock.setInterval(200);
        connect(&discovery, &QTimer::timeout, this, [this] { send(Request::Discover); });
        connect(&seekRefresh, &QTimer::timeout, this, [this] { readState(); });
        connect(&lyricLoad, &QTimer::timeout, this, [this] { loadLyrics(); });
        connect(&queueLoad, &QTimer::timeout, this, [this] { loadQueue(); });
        connect(&detailsLoad, &QTimer::timeout, this, [this] { loadDetails(); });
        connect(&infoResize, &QTimer::timeout, this, [this] { fitNativeInfo(); });
        connect(&poll, &QTimer::timeout, this, [this] { readState(); });
        connect(&clock, &QTimer::timeout, this, [this] { renderTime(); });
        connect(&timeout, &QTimer::timeout, this, [this] {
            nonce.clear();
            const auto expired = std::exchange(inFlight, Request::None);
            if (expired == Request::Seek) {
                seeking = false;
                setResult(QStringLiteral("未收到跳转确认"));
                readState();
            } else if (expired == Request::Action) {
                setResult(QStringLiteral("未收到操作确认"));
                readState();
            } else if (expired == Request::Lyrics) {
                lyricsLoading = false;
                if (panel && lyricsOpen) lyricsNow->setText(QStringLiteral("歌词加载超时"));
            } else if (expired == Request::Queue) {
                if (panel && queueButton->isChecked()) queueText->setText(QStringLiteral("待播列表加载超时"));
            } else if (expired == Request::Details) {
                detailsFor = version.track;
            } else if (expired == Request::State) {
                sessions.remove(sessionKey());
                supported = false;
                poll.stop();
                showUnavailable();
                discovery.start();
            } else if (expired == Request::Join) {
                showUnavailable();
            }
        });
    }

    ~SeekControl() override { cancelCover(); restoreInfo(); delete panel; }

    void select(uint64 handler, uint64 client, PluginItemType kind)
    {
        if (handler != sdk.getCurrentServerConnectionHandlerID())
            return;
        anyID own = 0;
        int status = 0;
        if (kind != PLUGIN_CLIENT || !client ||
            sdk.getConnectionStatus(handler, &status) != ERROR_ok || status != STATUS_CONNECTION_ESTABLISHED ||
            sdk.getClientID(handler, &own) != ERROR_ok || client == own) {
            reset();
            return;
        }
        const auto uid = clientUid(handler, static_cast<anyID>(client));
        if (uid.isEmpty()) {
            reset();
            return;
        }
        if (handler == connection && client == target && uid == targetUid) {
            if (supported && !panel && nonce.isEmpty())
                readState();
            return;
        }
        reset();
        connection = handler;
        target = static_cast<anyID>(client);
        targetUid = uid;
        discovery.start();
    }

    void reset(uint64 handler = 0)
    {
        if (handler && handler != connection)
            return;
        discovery.stop();
        timeout.stop();
        seekRefresh.stop();
        lyricLoad.stop();
        queueLoad.stop();
        poll.stop();
        clock.stop();
        lastReadRequest.invalidate();
        lastNextRequest.invalidate();
        connection = 0;
        target = 0;
        lastDrag = {};
        nonce.clear();
        inFlight = Request::None;
        version = {};
        targetUid.clear();
        capabilities = {};
        selectedSource = "yun";
        drafts.clear();
        clearLyrics();
        clearDetails();
        queueRevision.clear();
        modeSource.clear();
        confirmedMode.clear();
        supported = dragging = seeking = writable = false;
        duration = position = 0;
        if (panel) {
            restoreInfo();
            panel->hide();
            infoButton->setChecked(false);
            brand->clear();
            requestButton->setChecked(true);
            queueButton->setChecked(false);
            queueSummary->clear();
            panel->verticalScrollBar()->setValue(0);
            setResult({});
        }
    }

    void disconnected(uint64 handler)
    {
        for (auto entry = sessions.begin(); entry != sessions.end();) {
            if (entry->connection == handler)
                entry = sessions.erase(entry);
            else
                ++entry;
        }
        reset(handler);
    }

    void reply(uint64 handler, anyID sender, const QByteArray& uid, const QByteArray& message)
    {
        if (!target || handler != connection || sender != target || uid != targetUid || nonce.isEmpty() ||
            message.size() > 900)
            return;
        const auto prefix = QByteArray(Protocol) + nonce + ' ';
        if (!message.startsWith(prefix))
            return;
        const auto payload = QJsonDocument::fromJson(message.mid(prefix.size()));
        if (!payload.isObject())
            return;
        timeout.stop();
        nonce.clear();
        const auto completed = std::exchange(inFlight, Request::None);
        const auto state = payload.object();
        if (completed == Request::Discover) {
            if (!state.value("hello").toBool())
                return;
            supported = true;
            startReading();
            return;
        }
        const auto error = state.value("error").toString();
        if (completed == Request::Action) {
            if (error == "conflict") setResult(QStringLiteral("播放已被其他操作更改，请重试"));
            else if (error == "busy") setResult(QStringLiteral("机器人正在处理其他播放操作"));
            else if (error == "denied") setResult(QStringLiteral("没有这项操作的权限"));
            else if (error == "invalid") setResult(QStringLiteral("链接或操作无效"));
            else if (error == "empty") setResult(QStringLiteral("没有可播放的曲目"));
            else if (error == "no-list") setResult(QStringLiteral("当前没有可切换模式的 B 站列表"));
            else if (error == "changed") setResult(QStringLiteral("音源已切换，请重试"));
            else if (!error.isEmpty()) setResult(QStringLiteral("未能执行播放操作"));
            else setResult({});
            if (state.value("mode").isString()) {
                confirmedMode = state.value("mode").toString().toLatin1();
                displayMode();
            }
            seekRefresh.start(340);
            return;
        }
        if (completed == Request::Lyrics) {
            applyLyrics(state);
            return;
        }
        if (completed == Request::Queue) {
            applyQueue(state);
            return;
        }
        if (completed == Request::Details) {
            detailsFor = version.track;
            applyDetails(state);
            return;
        }
        if (completed == Request::Seek) {
            seeking = false;
            if (error == "changed")
                setResult(QStringLiteral("曲目已切换，请重新拖动"));
            else if (error == "conflict")
                setResult(QStringLiteral("进度已被其他操作调整，请刷新后重拖"));
            else if (error == "busy")
                setResult(QStringLiteral("机器人正在跳转，请稍后重拖"));
            else if (error == "denied")
                setResult(QStringLiteral("没有跳转权限"));
            else if (!error.isEmpty())
                setResult(QStringLiteral("未能跳转"));
            else
                setResult({});
            seekRefresh.start(300);
            return;
        }
        if (error == "denied") {
            showUnavailable(QStringLiteral("没有查看播放状态的权限"));
            return;
        }
        if (!state.value("title").isString() || !state.value("duration").isDouble() ||
            !state.value("position").isDouble() || !state.value("paused").isBool() ||
            !state.value("seek").isBool() || !state.value("track").isString() ||
            !state.value("revision").isString())
            return;
        if (completed == Request::Join) {
            const auto ticket = state.value("session").toString().toLatin1();
            if (ticket.size() != 32) {
                showUnavailable();
                return;
            }
            sessions.insert(sessionKey(), {connection, target, ticket});
        }
        if (!poll.isActive())
            poll.start();
        if (!attach())
            return;
        panel->show();
        applyInfoVisibility();
        const auto track = state.value("track").toString().toLatin1();
        if (version.track != track) {
            clearLyrics();
            clearDetails();
            queueSummary->clear();
            if (modeSource == "bili") {
                confirmedMode.clear();
                displayMode();
            }
        }
        version = {track, state.value("revision").toString().toLatin1()};
        duration = qBound(0, state.value("duration").toInt(), 86400);
        position = qBound(0, state.value("position").toInt(), duration);
        paused = state.value("paused").toBool();
        capabilities = state;
        writable = state.value("seek").toBool() && version.valid() && duration > 0;
        sampled.restart();
        const auto name = state.value("title").toString();
        const auto source = state.value("source").toString();
        sourceLabel->setText(source == "yun" ? QStringLiteral("网易云音乐") :
            source == "bili" ? QStringLiteral("哔哩哔哩") : QString());
        sourceLabel->setVisible(!sourceLabel->text().isEmpty());
        playbackStatus->setText(paused ? QStringLiteral("已暂停") : QStringLiteral("正在播放"));
        playbackStatus->setVisible(!track.isEmpty());
        title->setText(name.isEmpty() ? QStringLiteral("暂无播放") : name);
        updateControls();
        syncSlider();
        if (lyricsLoading && !lyricLoad.isActive())
            lyricLoad.start(340);
        if (queueButton->isChecked() && capabilities.value("queue").toBool() && queueRevision != version.revision)
            queueLoad.start(0);
        if (capabilities.value("details").toBool() && detailsFor != version.track && !detailsLoad.isActive())
            detailsLoad.start(0);
        if (!clock.isActive())
            clock.start();
    }

private:
    void startReading()
    {
        if (attach()) {
            title->setText(QStringLiteral("正在读取播放状态…"));
            slider->show();
            slider->setEnabled(false);
            value->clear();
            lengthLabel->clear();
            sourceLabel->hide();
            playbackStatus->hide();
            panel->show();
            applyInfoVisibility();
            renderSources();
            updateControls();
        }
        readState();
    }

    bool attach()
    {
        if (panel && panel->parentWidget()->isVisible())
            return true;
        restoreInfo();
        delete panel;
        for (auto* widget : QApplication::topLevelWidgets()) {
            for (auto* frame : widget->findChildren<QTextBrowser*>(QStringLiteral("InfoFrame"))) {
                if (!frame->isVisible() || !frame->parentWidget())
                    continue;
                auto* layout = qobject_cast<QVBoxLayout*>(frame->parentWidget()->layout());
                if (!layout || layout->indexOf(frame) < 0)
                    continue;
                auto* scroll = new QScrollArea(frame->parentWidget());
                panel = scroll;
                nativeInfo = frame;
                infoHome = frame->parentWidget();
                infoHomeLayout = layout;
                panel->setObjectName(QStringLiteral("MusicSeekPanel"));
                panel->setSizePolicy(QSizePolicy::Preferred, QSizePolicy::Expanding);
                scroll->setFrameShape(QFrame::NoFrame);
                scroll->setWidgetResizable(true);
                scroll->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
                scroll->setAlignment(Qt::AlignLeading | Qt::AlignTop);
                const bool dark = frame->palette().color(QPalette::Window).lightness() < 128;
                panel->setAttribute(Qt::WA_StyledBackground);
                panel->setStyleSheet(playerStyle(dark));
                ink = QColor(dark ? "#e6eaef" : "#202934");
                accent = QColor(dark ? "#9dc5ff" : "#2259a3");
                muted = QColor(dark ? "#a2afbc" : "#5d6b78");
                rail = QColor(dark ? "#3c4751" : "#d9e0e7");
                surface = QColor(dark ? "#20252b" : "#f9fafb");
                auto* content = new QWidget;
                content->setObjectName(QStringLiteral("playerContent"));
                content->setMaximumWidth(PlayerMaxWidth);

                auto* stack = new QVBoxLayout(content);
                stack->setContentsMargins(0, 0, 0, 0);
                stack->setSpacing(0);
                auto* playerControls = new QWidget(content);
                playerControls->setObjectName(QStringLiteral("playerControls"));
                auto* controls = new QVBoxLayout(playerControls);
                controls->setContentsMargins(14, 10, 14, 8);
                controls->setSpacing(8);
                auto* header = new QHBoxLayout;
                brand = new QLabel(panel);
                brand->setTextFormat(Qt::PlainText);
                brand->setWordWrap(true);
                auto headerFont = brand->font();
                headerFont.setBold(true);
                brand->setFont(headerFont);
                header->addWidget(brand, 1);
                openSource = new QPushButton(playerIcon(Glyph::External, muted), QString{}, panel);
                openSource->setFixedSize(30, 28);
                openSource->setProperty("transport", true);
                openSource->setObjectName(QStringLiteral("sourceLink"));
                openSource->setAccessibleName(QStringLiteral("曲目原链接"));
                openSource->setToolTip(QStringLiteral("打开或复制曲目原链接"));
                auto* sourceMenu = new QMenu(openSource);
                auto* openPage = sourceMenu->addAction(QStringLiteral("打开原链接"));
                auto* copyPage = sourceMenu->addAction(QStringLiteral("复制原链接"));
                openSource->setMenu(sourceMenu);
                connect(openPage, &QAction::triggered, this, [this] {
                    if (!sourcePage.isEmpty())
                        QDesktopServices::openUrl(sourcePage);
                });
                connect(copyPage, &QAction::triggered, this, [this] {
                    if (!sourcePage.isEmpty())
                        QApplication::clipboard()->setText(sourcePage.toString(QUrl::FullyEncoded));
                });
                openSource->hide();
                header->addWidget(openSource);
                controls->addLayout(header);
                addRule(controls);
                title = new QLabel(panel);
                title->setTextFormat(Qt::PlainText);
                title->setWordWrap(true);
                auto titleFont = headerFont;
                if (titleFont.pointSizeF() > 0)
                    titleFont.setPointSizeF(titleFont.pointSizeF() + 2);
                title->setFont(titleFont);
                sourceLabel = new QLabel(panel);
                sourceLabel->setProperty("sourceTag", true);
                playbackStatus = new QLabel(panel);
                playbackStatus->setProperty("muted", true);
                auto* contextRow = new QHBoxLayout;
                contextRow->setSpacing(10);
                contextRow->addWidget(sourceLabel);
                contextRow->addWidget(playbackStatus);
                contextRow->addStretch();
                auto* metadata = new QVBoxLayout;
                metadata->setSpacing(5);
                metadata->addLayout(contextRow);
                metadata->addWidget(title);
                artwork = new QLabel(panel);
                artwork->setObjectName(QStringLiteral("cover"));
                artwork->setFixedSize(48, 48);
                artwork->setAlignment(Qt::AlignCenter);
                artwork->setPixmap(playerIcon(Glyph::Music, accent).pixmap(20, 20));
                auto* nowPlaying = new QHBoxLayout;
                nowPlaying->setSpacing(10);
                nowPlaying->addWidget(artwork, 0, Qt::AlignTop);
                nowPlaying->addLayout(metadata, 1);
                slider = new SeekSlider(panel, accent, rail, surface);
                slider->setAccessibleName(QStringLiteral("播放进度"));
                value = new QLabel(panel);
                lengthLabel = new QLabel(panel);
                for (auto* time : {value, lengthLabel}) {
                    time->setProperty("muted", true);
                    time->setMinimumWidth(time->fontMetrics().horizontalAdvance(QStringLiteral("00:00")));
                }
                lengthLabel->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
                auto* times = new QHBoxLayout;
                times->addWidget(value);
                times->addStretch();
                times->addWidget(lengthLabel);
                auto* timeline = new QVBoxLayout;
                timeline->setSpacing(0);
                timeline->addWidget(slider);
                timeline->addLayout(times);
                result = new QLabel(panel);
                result->setTextFormat(Qt::PlainText);
                result->setWordWrap(true);
                controls->addLayout(nowPlaying);
                controls->addLayout(timeline);
                addPlayerControls(controls);
                result->hide();
                addRule(controls);
                infoButton = new DisclosureButton(QStringLiteral("机器人资料"), panel, muted);
                infoButton->setObjectName(QStringLiteral("originalInfo"));
                controls->addWidget(infoButton);
                stack->addWidget(playerControls);
                nativeInfoSlot = new QWidget(content);
                auto* inlineLayout = new QVBoxLayout(nativeInfoSlot);
                inlineLayout->setContentsMargins(14, 0, 14, 8);
                stack->addWidget(nativeInfoSlot);
                nativeInfoSlot->hide();
                stack->addStretch(1);
                connect(infoButton, &QPushButton::toggled, this, [this] { applyInfoVisibility(); });
                scroll->setWidget(content);
                panel->hide();
                layout->insertWidget(layout->indexOf(frame), panel);

                connect(slider, &QSlider::sliderPressed, this, [this] {
                    dragging = true;
                    lastDrag = version;
                    setResult({});
                });
                connect(slider, &QSlider::sliderMoved, this, [this](int seconds) {
                    value->setText(timestamp(seconds));
                    renderLyrics(seconds * 1000);
                });
                connect(slider, &QSlider::sliderReleased, this, [this] {
                    dragging = false;
                    seek(slider->sliderPosition(), lastDrag);
                });
                connect(slider, &QSlider::actionTriggered, this, [this](int action) {
                    if (action != QAbstractSlider::SliderMove && !dragging && !seeking)
                        seek(slider->sliderPosition(), version);
                });
                return true;
            }
        }
        return false;
    }

    void restoreInfo()
    {
        detachNativeInfo();
        if (nativeInfo && hidInfo)
            nativeInfo->show();
        hidInfo = false;
    }

    void applyInfoVisibility()
    {
        if (!panel || panel->isHidden() || !nativeInfo || !nativeInfoSlot)
            return;
        if (infoButton->isChecked()) {
            if (infoInline || !infoHomeLayout)
                return;
            const int index = infoHomeLayout->indexOf(nativeInfo);
            if (index < 0)
                return;
            nativeStretch = infoHomeLayout->stretch(index);
            nativeAlignment = infoHomeLayout->itemAt(index)->alignment();
            nativeMinimumHeight = nativeInfo->minimumHeight();
            nativeMaximumHeight = nativeInfo->maximumHeight();
            nativeScrollPolicy = nativeInfo->verticalScrollBarPolicy();
            infoInline = hidInfo = true;
            infoHomeLayout->removeWidget(nativeInfo);
            nativeInfoSlot->layout()->addWidget(nativeInfo);
            nativeInfo->setVerticalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
            infoDocumentChanged = connect(nativeInfo->document()->documentLayout(),
                &QAbstractTextDocumentLayout::documentSizeChanged, this, [this] { infoResize.start(0); });
            infoTextChanged = connect(nativeInfo, &QTextBrowser::textChanged, this, [this] { infoResize.start(0); });
            infoHorizontalRange = connect(nativeInfo->horizontalScrollBar(), &QScrollBar::rangeChanged,
                this, [this] { infoResize.start(0); });
            nativeInfoSlot->show();
            nativeInfo->show();
            infoResize.start(0);
        } else {
            detachNativeInfo();
            if (!nativeInfo->isHidden()) {
                nativeInfo->hide();
                hidInfo = true;
            }
        }
    }

    void fitNativeInfo()
    {
        if (!infoInline || !nativeInfo)
            return;
        const int chrome = qMax(0, nativeInfo->height() - nativeInfo->viewport()->height());
        const int height = qBound(1, qCeil(nativeInfo->document()->size().height()) + chrome, QWIDGETSIZE_MAX);
        if (nativeInfo->minimumHeight() != height)
            nativeInfo->setFixedHeight(height);
    }

    void detachNativeInfo()
    {
        if (!std::exchange(infoInline, false))
            return;
        disconnect(infoDocumentChanged);
        disconnect(infoTextChanged);
        disconnect(infoHorizontalRange);
        infoResize.stop();
        if (nativeInfoSlot)
            nativeInfoSlot->hide();
        if (!nativeInfo || !infoHome)
            return;
        nativeInfo->hide();
        if (nativeInfoSlot)
            nativeInfoSlot->layout()->removeWidget(nativeInfo);
        nativeInfo->setMinimumHeight(nativeMinimumHeight);
        nativeInfo->setMaximumHeight(nativeMaximumHeight);
        nativeInfo->setVerticalScrollBarPolicy(nativeScrollPolicy);
        if (infoHomeLayout) {
            const int panelIndex = panel ? infoHomeLayout->indexOf(panel) : -1;
            infoHomeLayout->insertWidget(panelIndex < 0 ? -1 : panelIndex + 1, nativeInfo, nativeStretch, nativeAlignment);
        } else {
            nativeInfo->setParent(infoHome);
        }
    }

    void addPlayerControls(QVBoxLayout* controls)
    {
        auto* bar = new PlaybackBar;
        auto* transportGroup = new QWidget(panel);
        auto* transport = new QHBoxLayout(transportGroup);
        transport->setContentsMargins(0, 0, 0, 0);
        transport->setSpacing(6);
        auto tool = [this, transport, transportGroup](Glyph icon, const QString& label) {
            auto* button = new QPushButton(transportGroup);
            button->setProperty("transport", true);
            button->setIcon(playerIcon(icon, ink));
            button->setIconSize(QSize(18, 18));
            button->setFixedWidth(32);
            button->setToolTip(label);
            button->setAccessibleName(label);
            transport->addWidget(button);
            return button;
        };
        previousButton = tool(Glyph::Previous, QStringLiteral("上一首"));
        pauseButton = tool(Glyph::Pause, QStringLiteral("暂停"));
        pauseButton->setObjectName(QStringLiteral("pause"));
        nextButton = tool(Glyph::Next, QStringLiteral("下一首"));
        lyricsButton = tool(Glyph::Lyrics, QStringLiteral("歌词"));
        lyricsButton->setObjectName(QStringLiteral("lyrics"));
        lyricsButton->setCheckable(true);
        bar->addWidget(transportGroup);
        auto* volumeGroup = new QWidget(panel);
        auto* volumeRow = new QHBoxLayout(volumeGroup);
        volumeRow->setContentsMargins(0, 0, 0, 0);
        volumeRow->setSpacing(6);
        auto* speaker = new QLabel(volumeGroup);
        speaker->setPixmap(playerIcon(Glyph::Volume, muted).pixmap(16, 16));
        volumeRow->addWidget(speaker);
        auto* volumeTitle = new QLabel(QStringLiteral("频道音量"), volumeGroup);
        volumeTitle->setProperty("muted", true);
        volumeRow->addWidget(volumeTitle);
        volume = new SeekSlider(volumeGroup, accent, rail, surface, 122);
        volume->setAccessibleName(QStringLiteral("频道音量"));
        volume->setRange(0, 100);
        volume->setMinimumWidth(54);
        volumeRow->addWidget(volume, 1);
        volumeLabel = new QLabel(QStringLiteral("0%"), volumeGroup);
        volumeLabel->setProperty("muted", true);
        volumeLabel->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
        volumeLabel->setMinimumWidth(32);
        volumeRow->addWidget(volumeLabel);
        bar->addWidget(volumeGroup);
        controls->addLayout(bar);

        auto* lyricPanel = new QWidget(panel);
        lyricPanel->setObjectName(QStringLiteral("playerLyrics"));
        lyricPanel->setAttribute(Qt::WA_StyledBackground);
        auto* lyricBox = new QVBoxLayout(lyricPanel);
        lyricBox->setContentsMargins(8, 6, 8, 6);
        lyricBox->setSpacing(4);
        lyricsNow = new QLabel(lyricPanel);
        lyricsNextLine = new QLabel(lyricPanel);
        for (auto* line : {lyricsNow, lyricsNextLine}) {
            line->setTextFormat(Qt::PlainText);
            line->setWordWrap(true);
            lyricBox->addWidget(line);
        }
        lyricsNow->setAlignment(Qt::AlignCenter);
        lyricsNextLine->setAlignment(Qt::AlignCenter);
        lyricsNextLine->setProperty("muted", true);
        auto font = lyricsNow->font();
        font.setBold(true);
        lyricsNow->setFont(font);

        controls->addWidget(lyricPanel);
        lyricPanel->hide();

        auto* requestPanel = new RequestSection(panel);
        auto* requestBox = new QVBoxLayout(requestPanel);
        requestBox->setContentsMargins(0, 0, 0, 2);
        requestBox->setSpacing(6);
        addRule(requestBox);
        auto* requestHeader = new QHBoxLayout;
        requestButton = new DisclosureButton(QStringLiteral("点歌"), requestPanel, muted);
        requestButton->setFont(font);
        requestHeader->addWidget(requestButton);
        requestHeader->addStretch();
        auto* sourcePicker = new QWidget(requestPanel);
        sourcePicker->setObjectName(QStringLiteral("sourcePicker"));
        sourcePicker->setAttribute(Qt::WA_StyledBackground);
        auto* sources = new QHBoxLayout(sourcePicker);
        sources->setContentsMargins(2, 2, 2, 2);
        sources->setSpacing(2);
        yunTab = new QPushButton(playerIcon(Glyph::Yun, QColor("#d9434c")), QStringLiteral("云音乐"), sourcePicker);
        biliTab = new QPushButton(playerIcon(Glyph::Bili, QColor("#1795b6")), QStringLiteral("哔哩哔哩"), sourcePicker);
        auto* group = new QButtonGroup(sourcePicker);
        for (auto* tab : {yunTab, biliTab}) {
            tab->setCheckable(true);
            tab->setProperty("segment", true);
            tab->setIconSize(QSize(16, 16));
            tab->setAccessibleName(tab->text());
            tab->setToolTip(tab->text());
            group->addButton(tab);
            sources->addWidget(tab);
        }
        requestHeader->addWidget(sourcePicker);
        requestBox->addLayout(requestHeader);

        auto* requestBody = new QWidget(requestPanel);
        auto* request = new QHBoxLayout(requestBody);
        request->setContentsMargins(0, 0, 0, 0);
        request->setSpacing(6);
        entry = new QLineEdit(requestBody);
        entry->setMinimumWidth(64);
        entry->setMaxLength(380);
        entry->setAccessibleName(QStringLiteral("点歌链接"));
        playButton = new QPushButton(playerIcon(Glyph::Play, accent), QStringLiteral("播放"), requestBody);
        playButton->setObjectName(QStringLiteral("play"));
        playButton->setAccessibleName(QStringLiteral("立即播放"));
        playButton->setToolTip(QStringLiteral("立即播放"));
        addButton = new CompactAction(playerIcon(Glyph::AddNext, ink), QStringLiteral("下一首播放"), requestBody);
        randomButton = new CompactAction(playerIcon(Glyph::Shuffle, ink), QStringLiteral("随机"), requestBody);
        randomButton->setAccessibleName(QStringLiteral("随机播单"));
        randomButton->setToolTip(QStringLiteral("随机播单"));
        const int requestHeight = qMax(34, entry->fontMetrics().height() + 12);
        entry->setFixedHeight(requestHeight);
        for (auto* button : {playButton, addButton, randomButton}) {
            button->setProperty("requestAction", true);
            button->setFixedHeight(requestHeight);
        }
        requestPanel->setResponsiveButtons({yunTab, biliTab, addButton, randomButton});
        request->addWidget(entry, 1);
        request->addWidget(playButton);
        request->addWidget(addButton);
        request->addWidget(randomButton);
        requestBox->addWidget(requestBody);
        controls->addWidget(requestPanel);
        controls->addWidget(result);

        queuePanel = new QWidget(panel);
        auto* nextUp = new QVBoxLayout(queuePanel);
        nextUp->setContentsMargins(0, 0, 0, 1);
        nextUp->setSpacing(4);
        addRule(nextUp);
        queueButton = new DisclosureButton(QStringLiteral("接下来"), queuePanel, muted);
        queueButton->setFont(font);
        nextUp->addWidget(queueButton);

        auto* queueBody = new QWidget(queuePanel);
        auto* queueLayout = new QVBoxLayout(queueBody);
        queueLayout->setContentsMargins(0, 0, 0, 4);
        queueLayout->setSpacing(6);
        auto* modeRow = new QHBoxLayout;
        queueSummary = new QLabel(queueBody);
        queueSummary->setProperty("muted", true);
        queueSummary->setTextFormat(Qt::PlainText);
        queueSummary->setWordWrap(true);
        queueSummary->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
        modeRow->addWidget(queueSummary, 1);
        auto* modeLabel = new QLabel(QStringLiteral("播放模式"), queueBody);
        modeLabel->setProperty("muted", true);
        modeRow->addWidget(modeLabel);
        modeSelect = new ModeBox(queueBody, ink, muted);
        modeSelect->setAccessibleName(QStringLiteral("播放模式"));
        modeSelect->setToolTip(QStringLiteral("切换当前音源的播放模式"));
        modeRow->addWidget(modeSelect);
        queueLayout->addLayout(modeRow);

        queueText = new QLabel(queueBody);
        queueText->setTextFormat(Qt::PlainText);
        queueText->setWordWrap(true);
        queueText->setContentsMargins(4, 0, 0, 2);
        queueLayout->addWidget(queueText);
        nextUp->addWidget(queueBody);
        queueBody->hide();
        controls->addWidget(queuePanel);
        queuePanel->hide();

        connect(previousButton, &QPushButton::clicked, this, [this] { action("previous"); });
        connect(nextButton, &QPushButton::clicked, this, [this] { action("next"); });
        connect(pauseButton, &QPushButton::clicked, this, [this] { action("pause", paused ? "0" : "1"); });
        connect(modeSelect, QOverload<int>::of(&QComboBox::activated), this, [this](int index) {
            const auto choice = modeSelect->itemData(index).toByteArray();
            displayMode();
            if (!modeSource.isEmpty() && !choice.isEmpty())
                action("mode", modeSource + ' ' + choice);
        });
        connect(volume, &QSlider::valueChanged, this, [this](int current) {
            volumeLabel->setText(QString::number(current) + '%');
        });
        connect(volume, &QSlider::sliderReleased, this, [this] { action("volume", QByteArray::number(volume->sliderPosition())); });
        connect(volume, &QSlider::actionTriggered, this, [this](int kind) {
            if (kind != QAbstractSlider::SliderMove && !volume->isSliderDown())
                action("volume", QByteArray::number(volume->sliderPosition()));
        });
        connect(yunTab, &QPushButton::clicked, this, [this] { chooseSource("yun"); });
        connect(biliTab, &QPushButton::clicked, this, [this] { chooseSource("bili"); });
        connect(playButton, &QPushButton::clicked, this, [this] { submitLink("play"); });
        connect(entry, &QLineEdit::returnPressed, this, [this] { if (playButton->isEnabled()) submitLink("play"); });
        connect(addButton, &QPushButton::clicked, this, [this] { submitLink("add"); });
        connect(randomButton, &QPushButton::clicked, this, [this] { submitLink("shuffle"); });
        connect(entry, &QLineEdit::textEdited, this, [this](const QString& text) {
            const auto hint = linkHint(QUrl::fromEncoded(text.trimmed().toUtf8(), QUrl::StrictMode));
            if (!hint.source.isEmpty() && hint.source != selectedSource) {
                selectedSource = hint.source;
                renderSources(false);
            }
            drafts[selectedSource] = text;
            updateControls();
        });
        connect(requestButton, &QPushButton::toggled, this, [sourcePicker, requestBody](bool open) {
            sourcePicker->setVisible(open);
            requestBody->setVisible(open);
        });
        connect(requestButton, &QPushButton::clicked, this, [this](bool open) {
            if (open)
                entry->setFocus();
        });
        requestButton->setChecked(true);
        connect(queueButton, &QPushButton::toggled, this, [this, queueBody](bool open) {
            queueBody->setVisible(open);
            if (!open) {
                queueLoad.stop();
                return;
            }
            queueText->setText(QStringLiteral("正在读取待播列表…"));
            queueRevision.clear();
            queueLoad.start(0);
        });
        connect(lyricsButton, &QPushButton::toggled, this, [this, lyricPanel](bool open) {
            lyricsOpen = open;
            lyricPanel->setVisible(open);
            if (!open) {
                lyricLoad.stop();
                lyricsLoading = false;
                return;
            }
            if (lyricsReady) {
                renderTime();
                return;
            }
            lyricLines.clear();
            lyricNext = 0;
            lyricsLoading = true;
            lyricsNow->setText(QStringLiteral("正在加载歌词…"));
            lyricsNextLine->clear();
            lyricLoad.start(0);
        });
    }

    void renderSources(bool restoreDraft = true)
    {
        const bool yun = selectedSource == "yun";
        yunTab->setChecked(yun);
        biliTab->setChecked(!yun);
        if (restoreDraft)
            entry->setText(drafts.value(selectedSource));
        entry->setPlaceholderText(yun ? QStringLiteral("粘贴网易云链接") : QStringLiteral("粘贴 B 站视频或合集链接"));
    }

    void chooseSource(const QByteArray& source)
    {
        drafts[selectedSource] = entry->text();
        selectedSource = source;
        renderSources();
        updateControls();
    }

    void displayMode()
    {
        const QSignalBlocker block(modeSelect);
        const int index = modeSelect->findData(QVariant(confirmedMode));
        modeSelect->setCurrentIndex(qMax(0, index));
    }

    void updateMode(bool enabled)
    {
        const auto source = capabilities.value("source").toString().toLatin1();
        if (source != modeSource || modeSelect->count() == 0) {
            modeSource = source;
            confirmedMode.clear();
            const QSignalBlocker block(modeSelect);
            modeSelect->clear();
            modeSelect->addItem(QStringLiteral("未读取"));
            if (source == "yun") {
                modeSelect->addItem(QStringLiteral("顺序播放"), QByteArray("0"));
                modeSelect->addItem(QStringLiteral("顺序循环"), QByteArray("1"));
                modeSelect->addItem(QStringLiteral("随机播放"), QByteArray("2"));
                modeSelect->addItem(QStringLiteral("随机循环"), QByteArray("3"));
            } else if (source == "bili") {
                modeSelect->addItem(QStringLiteral("顺序播放"), QByteArray("seq"));
                modeSelect->addItem(QStringLiteral("随机播放"), QByteArray("random"));
            }
        }
        modeSelect->setEnabled(enabled && modeSelect->count() > 1);
    }

    void updateControls()
    {
        if (!panel)
            return;
        const bool ready = inFlight != Request::Action && inFlight != Request::Seek;
        const auto* focused = QApplication::focusWidget();
        // 禁用正有焦点的控件会让 Qt 把焦点交给下一个按钮。
        const auto keepEnabled = [ready, focused](const QWidget* widget) { return ready || widget == focused; };
        const auto permitted = [this](const char* key) { return capabilities.value(key).toBool(); };
        if (brand->text().isEmpty()) {
            char* nickname = nullptr;
            if (sdk.getClientVariableAsString(connection, target, CLIENT_NICKNAME, &nickname) == ERROR_ok) {
                brand->setText(QString::fromUtf8(nickname));
                sdk.freeMemory(nickname);
            } else {
                brand->setText(QStringLiteral("MusicBot"));
            }
        }
        previousButton->setEnabled(permitted("previous") && keepEnabled(previousButton));
        nextButton->setEnabled(permitted("next") && keepEnabled(nextButton));
        pauseButton->setEnabled(permitted("pause") && keepEnabled(pauseButton));
        const auto toggle = paused ? QStringLiteral("继续播放") : QStringLiteral("暂停");
        pauseButton->setToolTip(toggle);
        pauseButton->setAccessibleName(toggle);
        pauseButton->setIcon(playerIcon(paused ? Glyph::Play : Glyph::Pause, accent));
        slider->blockInput(!ready);
        volume->blockInput(!ready);
        if (!keepEnabled(slider))
            slider->setEnabled(false);
        volume->setEnabled(permitted("adjust") && keepEnabled(volume));
        if (!volume->isSliderDown()) {
            volume->setMaximum(qBound(0, capabilities.value("volumeMax").toInt(100), 100));
            volume->setValue(qBound(0, capabilities.value("volume").toInt(), 100));
        }
        lyricsButton->setVisible(capabilities.value("lyrics").toBool());
        const bool hasSource = !capabilities.value("source").toString().isEmpty();
        if (!hasSource)
            queueButton->setChecked(false);
        queuePanel->setVisible(hasSource);
        queueButton->setText(hasSource ? QStringLiteral("接下来  ·  %1").arg(sourceLabel->text()) : QStringLiteral("接下来"));
        updateMode(permitted("mode") && keepEnabled(modeSelect));
        const auto hint = linkHint(QUrl::fromEncoded(entry->text().trimmed().toUtf8(), QUrl::StrictMode));
        const bool matched = hint.source == selectedSource;
        const bool biliList = matched && selectedSource == "bili" && hint.collection;
        playButton->setEnabled(keepEnabled(playButton) && matched && (selectedSource == "yun" ? permitted("yplay") :
            biliList ? permitted("bseq") || permitted("bplay") : permitted("bplay")));
        addButton->setVisible(matched && selectedSource == "yun" && hint.song);
        addButton->setEnabled(permitted("yadd") && keepEnabled(addButton));
        randomButton->setVisible(biliList);
        randomButton->setEnabled(permitted("brand") && keepEnabled(randomButton));
    }

    void submitLink(const QByteArray& command)
    {
        const auto url = QUrl::fromEncoded(entry->text().trimmed().toUtf8(), QUrl::StrictMode);
        const auto link = url.toEncoded();
        if (!url.isValid() || url.scheme() != "https" || url.host().isEmpty() || link.size() > 380) {
            setResult(QStringLiteral("请粘贴有效的 HTTPS 链接"));
            return;
        }
        auto variant = command;
        if (command == "play" && selectedSource == "bili" && linkHint(url).collection &&
            capabilities.value("bseq").toBool())
            variant = "list";
        action("link", selectedSource + ' ' + variant + ' ' +
            link.toBase64(QByteArray::Base64UrlEncoding | QByteArray::OmitTrailingEquals));
    }

    void loadQueue()
    {
        if (!panel || !queueButton->isChecked())
            return;
        if (!capabilities.value("queue").toBool() || !version.valid()) {
            queueText->setText(QStringLiteral("当前没有可查看的待播列表"));
            return;
        }
        if (version.revision == queueRevision)
            return;
        if (!waitForReadSlot(queueLoad))
            return;
        queueRevision = version.revision;
        queueText->setText(QStringLiteral("正在读取待播列表…"));
        if (!send(Request::Queue, QByteArray("queue ") + version.track + ' ' + version.revision))
            queueText->setText(QStringLiteral("未能读取待播列表"));
    }

    void applyQueue(const QJsonObject& state)
    {
        if (!panel || !queueButton->isChecked())
            return;
        if (state.value("error").isString()) {
            queueSummary->clear();
            queueText->setText(QStringLiteral("暂时无法读取待播列表"));
            return;
        }
        confirmedMode = state.value("mode").toString().toLatin1();
        displayMode();
        const auto remaining = state.value("remaining").toInt(-1);
        const auto summaryName = state.value("name").toString();
        const auto listPosition = state.value("index").toInt(-1);
        const auto total = state.value("total").toInt(-1);
        auto summary = summaryName;
        if (remaining >= 0)
            summary = QStringLiteral("剩余 %1 条").arg(remaining);
        else if (listPosition > 0 && (total > 1 || !summaryName.isEmpty()))
            summary = QStringLiteral("%1 · %2/%3")
                .arg(summaryName.isEmpty() ? QStringLiteral("歌单") : summaryName).arg(listPosition).arg(total);
        queueSummary->setText(summary);
        QStringList lines;
        for (const auto& entry : state.value("titles").toArray()) {
            if (entry.isString() && lines.size() < 3)
                lines.append(QStringLiteral("%1. %2").arg(lines.size() + 1).arg(entry.toString()));
        }
        queueText->setText(lines.isEmpty() ? QStringLiteral("暂无待播曲目") : lines.join('\n'));
    }

    void loadDetails()
    {
        if (!panel || version.track.isEmpty() || detailsFor == version.track ||
            !capabilities.value("details").toBool() || !waitForReadSlot(detailsLoad))
            return;
        if (!send(Request::Details, "details " + version.track))
            detailsFor = version.track;
    }

    void cancelCover()
    {
        if (auto* pending = coverReply.data()) {
            coverReply.clear();
            pending->abort();
        }
    }

    void clearDetails()
    {
        detailsLoad.stop();
        detailsFor.clear();
        sourcePage = QUrl{};
        cancelCover();
        if (panel) {
            openSource->hide();
            artwork->setPixmap(playerIcon(Glyph::Music, accent).pixmap(20, 20));
        }
    }

    void applyDetails(const QJsonObject& state)
    {
        if (!panel)
            return;
        const auto source = capabilities.value("source").toString().toLatin1();
        const auto page = QUrl::fromEncoded(state.value("url").toString().toUtf8(), QUrl::StrictMode);
        const auto pageHint = linkHint(page);
        if (page.isValid() && page.scheme() == "https" && page.userInfo().isEmpty() && page.port() == -1 &&
            page.fragment().isEmpty() && pageHint.source == source && !source.isEmpty() && !pageHint.collection) {
            sourcePage = page;
            openSource->show();
        }
        auto cover = QUrl::fromEncoded(state.value("cover").toString().toUtf8(), QUrl::StrictMode);
        const auto domain = source == "yun" ? ".music.126.net" : ".hdslb.com";
        if ((source != "yun" && source != "bili") || !cover.isValid() || cover.scheme() != "https" ||
            !cover.userInfo().isEmpty() || cover.port() != -1 || !cover.fragment().isEmpty() ||
            !cover.host().endsWith(QLatin1String(domain), Qt::CaseInsensitive) || cover.toEncoded().size() > 360)
            return;

        if (source == "yun") {
            auto query = QUrlQuery(cover);
            query.removeAllQueryItems(QStringLiteral("param"));
            query.addQueryItem(QStringLiteral("param"), QStringLiteral("128y128"));
            cover.setQuery(query);
        } else if (auto path = cover.path(); path.startsWith("/bfs/")) {
            const auto suffix = path.indexOf('@');
            if (suffix >= 0)
                path.truncate(suffix);
            cover.setPath(path + QStringLiteral("@160w.jpg"));
        }
        constexpr int MaxCoverBytes = 384 * 1024;
        QNetworkRequest request(cover);
        // 只向已验证的图片域名请求，不跟随跳转、不带 Cookie、不落盘。
        request.setAttribute(QNetworkRequest::RedirectPolicyAttribute, QNetworkRequest::ManualRedirectPolicy);
        request.setAttribute(QNetworkRequest::CookieLoadControlAttribute, QNetworkRequest::Manual);
        request.setAttribute(QNetworkRequest::CookieSaveControlAttribute, QNetworkRequest::Manual);
        request.setAttribute(QNetworkRequest::CacheSaveControlAttribute, false);
        request.setTransferTimeout(4500);
        cancelCover();
        if (!coverNetwork)
            coverNetwork = new QNetworkAccessManager(this);
        auto* response = coverNetwork->get(request);
        coverReply = response;
        response->setReadBufferSize(MaxCoverBytes + 1);
        if (qEnvironmentVariableIsSet("MUSICSEEK_COVER_DIAGNOSTICS"))
            connect(response, &QNetworkReply::sslErrors, this, [](const QList<QSslError>& errors) {
                for (const auto& error : errors)
                    qWarning("MusicPanel cover TLS: %s", qPrintable(error.errorString()));
            });
        connect(response, &QIODevice::readyRead, this, [response] {
            if (response->bytesAvailable() > MaxCoverBytes)
                response->abort();
        });
        connect(response, &QNetworkReply::finished, this, [this, response] {
            response->deleteLater();
            if (coverReply != response)
                return;
            coverReply.clear();
            if (!panel || response->error() != QNetworkReply::NoError ||
                response->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt() != 200 ||
                response->bytesAvailable() > MaxCoverBytes) {
                if (qEnvironmentVariableIsSet("MUSICSEEK_COVER_DIAGNOSTICS"))
                    qWarning("MusicPanel cover request failed: %s", qPrintable(response->errorString()));
                return;
            }
            auto bytes = response->readAll();
            QBuffer buffer(&bytes);
            buffer.open(QIODevice::ReadOnly);
            QImageReader reader(&buffer);
            const QSize original = reader.size();
            if (original.width() <= 0 || original.height() <= 0 ||
                qint64(original.width()) * original.height() > 4 * 1024 * 1024 ||
                qMax(original.width(), original.height()) > 4 * qint64(qMin(original.width(), original.height())))
                return;
            const auto scale = qBound(1.0, artwork->devicePixelRatioF(), 2.0);
            const int edge = qRound(artwork->width() * scale);
            const QSize square(edge, edge);
            reader.setScaledSize(original.scaled(square, Qt::KeepAspectRatioByExpanding));
            auto img = reader.read();
            if (img.isNull())
                return;
            img = img.scaled(square, Qt::KeepAspectRatioByExpanding, Qt::SmoothTransformation);
            QPixmap thumb(edge, edge);
            thumb.fill(Qt::transparent);
            {
                QPainter painter(&thumb);
                painter.setRenderHint(QPainter::Antialiasing);
                QPainterPath clip;
                clip.addRoundedRect(QRectF(0, 0, edge, edge), 6 * scale, 6 * scale);
                painter.setClipPath(clip);
                painter.drawImage((edge - img.width()) / 2, (edge - img.height()) / 2, img);
            }
            thumb.setDevicePixelRatio(scale);
            artwork->setPixmap(thumb);
        });
        QTimer::singleShot(5000, response, [response] {
            if (response->isRunning())
                response->abort();
        });
    }

    void action(const QByteArray& name, const QByteArray& args = {})
    {
        if (!supported || version.revision.size() != 32 || inFlight == Request::Action || inFlight == Request::Seek)
            return;
        const bool next = name == "next";
        if (next && lastNextRequest.isValid() &&
            lastNextRequest.elapsed() < qMax(500, QApplication::doubleClickInterval()))
            return;
        const auto command = name + ' ' + version.revision + (args.isEmpty() ? QByteArray() : ' ' + args);
        if (send(Request::Action, command)) {
            if (next)
                lastNextRequest.start();
            updateControls();
            setResult(QStringLiteral("正在处理…"));
        }
    }

    void clearLyrics()
    {
        lyricLoad.stop();
        lyricsOpen = lyricsReady = lyricsLoading = false;
        lyricLines.clear();
        lyricNext = 0;
        if (!panel)
            return;
        lyricsButton->setChecked(false);
    }

    void loadLyrics()
    {
        if (!panel || !lyricsOpen || !lyricsLoading || !version.valid())
            return;
        if (!waitForReadSlot(lyricLoad))
            return;
        if (!send(Request::Lyrics, QByteArray("lyric ") + version.track + ' ' + QByteArray::number(lyricNext))) {
            lyricsLoading = false;
            lyricsNow->setText(QStringLiteral("未能加载歌词"));
        }
    }

    void applyLyrics(const QJsonObject& result)
    {
        if (!panel || !lyricsOpen || !lyricsLoading)
            return;
        if (result.value("error").isString()) {
            lyricsLoading = false;
            lyricsNow->setText(QStringLiteral("未能加载歌词"));
            return;
        }
        for (const auto& entry : result.value("lines").toArray()) {
            const auto row = entry.toArray();
            if (row.size() == 2 && row[0].isDouble() && row[1].isString() && lyricLines.size() < 240)
                lyricLines.push_back({row[0].toInt(), row[1].toString()});
        }
        const int next = result.value("next").toInt(-1);
        if (next > lyricNext && next < 240) {
            lyricNext = next;
            lyricLoad.start(0);
        } else {
            lyricsReady = true;
            lyricsLoading = false;
            if (lyricLines.isEmpty())
                lyricsNow->setText(QStringLiteral("暂无时间轴歌词"));
        }
        renderTime();
    }

    void renderLyrics(int ms)
    {
        if (!panel || !lyricsOpen || lyricLines.isEmpty())
            return;
        int i = -1;
        while (i + 1 < lyricLines.size() && lyricLines[i + 1].first <= ms)
            ++i;
        lyricsNow->setText(i >= 0 ? lyricLines[i].second : QString());
        lyricsNextLine->setText(i + 1 < lyricLines.size() ? lyricLines[i + 1].second : QString());
    }

    QString sessionKey() const
    {
        return QStringLiteral("%1/%2").arg(connection).arg(QString::fromLatin1(targetUid.toHex()));
    }

    LiveSession* currentSession()
    {
        auto entry = sessions.find(sessionKey());
        return entry != sessions.end() && entry->connection == connection && entry->bot == target ? &entry.value() : nullptr;
    }

    bool send(Request request, const QByteArray& seek = {})
    {
        if (!connection || !target || pluginId.isEmpty() ||
            sdk.getCurrentServerConnectionHandlerID() != connection || clientUid(connection, target) != targetUid)
            return false;
        QByteArray command;
        if (request == Request::Discover) {
            anyID own = 0;
            if (sdk.getClientID(connection, &own) != ERROR_ok)
                return false;
            command = "hello " + QByteArray::number(own);
        } else if (request == Request::Join) {
            command = "join";
        } else {
            auto* session = currentSession();
            if (!session)
                return false;
            command = "use " + session->ticket + ' ' + QByteArray::number(++session->sequence) +
                ' ' + (request == Request::State ? QByteArray("state") : seek);
        }

        if (inFlight == Request::Queue)
            queueRevision.clear();
        nonce = QUuid::createUuid().toByteArray(QUuid::Id128);
        const auto packet = QByteArray(Protocol) + nonce + ' ' + command;
        if (request == Request::Join) {
            if (sdk.requestSendPrivateTextMsg(connection, packet.constData(), target, nullptr) != ERROR_ok) {
                nonce.clear();
                showUnavailable();
                return false;
            }
        } else {
            const anyID targets[] = {target, 0};
            sdk.sendPluginCommand(connection, pluginId.constData(), packet.constData(),
                PluginCommandTarget_CLIENT, targets, nullptr);
        }
        inFlight = request;
        if (request == Request::State || request == Request::Join || request == Request::Lyrics ||
            request == Request::Queue || request == Request::Details)
            lastReadRequest.start();
        timeout.start(request == Request::Action ? 65000 : request == Request::Queue ? 10000 :
            request == Request::Lyrics ? 6800 : RequestMs);
        return true;
    }

    bool waitForReadSlot(QTimer& timer)
    {
        const auto remaining = lastReadRequest.isValid() ? ReadSpacingMs - lastReadRequest.elapsed() : 0;
        if (inFlight == Request::None && remaining <= 0)
            return true;
        timer.start(inFlight == Request::None ? static_cast<int>(remaining) : ReadSpacingMs);
        return false;
    }

    void readState()
    {
        if (supported && nonce.isEmpty() && !dragging && !seeking && waitForReadSlot(seekRefresh))
            send(currentSession() ? Request::State : Request::Join);
    }

    void seek(int seconds, const PlaybackVersion& expected)
    {
        if (seeking || !panel || inFlight == Request::Action)
            return;
        if (!writable || !expected.valid() || expected.track != version.track || expected.revision != version.revision) {
            if (expected.valid() && expected.track != version.track)
                setResult(QStringLiteral("曲目已切换，请重新拖动"));
            else if (expected.valid() && expected.revision != version.revision)
                setResult(QStringLiteral("进度已被其他操作调整，请重新拖动"));
            syncSlider();
            return;
        }
        seeking = send(Request::Seek,
            QByteArray("seek ") + expected.track + ' ' + expected.revision + ' ' + QByteArray::number(seconds));
        if (seeking) {
            updateControls();
            setResult(QStringLiteral("正在跳转…"));
        }
    }

    void setResult(const QString& text)
    {
        if (panel) {
            result->setText(text);
            result->setVisible(!text.isEmpty());
        }
    }

    void showUnavailable(const QString& message = QStringLiteral("暂时无法读取播放状态"))
    {
        writable = false;
        capabilities = {};
        clearLyrics();
        clearDetails();
        queueRevision.clear();
        confirmedMode.clear();
        clock.stop();
        if (panel) {
            slider->setEnabled(false);
            queueSummary->clear();
            title->setText(message);
            value->clear();
            lengthLabel->clear();
            sourceLabel->hide();
            playbackStatus->hide();
            queueButton->setChecked(false);
            updateControls();
        }
    }

    void syncSlider()
    {
        if (!panel || dragging || seeking)
            return;
        slider->setEnabled(writable);
        slider->setRange(0, duration);
        slider->setToolTip(writable ? QString() : QStringLiteral("当前进度不可拖动"));
        renderTime();
    }

    void renderTime()
    {
        if (!panel || panel->isHidden() || dragging || seeking)
            return;
        const int elapsed = !paused && sampled.isValid() ? int(qMin<qint64>(86400000, sampled.elapsed())) : 0;
        const int currentMs = qMin(duration * 1000, position * 1000 + elapsed);
        const int current = currentMs / 1000;
        slider->setValue(current);
        value->setText(timestamp(current));
        lengthLabel->setText(timestamp(duration));
        renderLyrics(currentMs);
    }

    QTimer discovery, poll, clock, timeout, seekRefresh, lyricLoad, queueLoad, detailsLoad, infoResize;
    QElapsedTimer sampled, lastReadRequest, lastNextRequest;
    uint64 connection = 0;
    anyID target = 0;
    QByteArray targetUid, nonce, detailsFor;
    QUrl sourcePage;
    QNetworkAccessManager* coverNetwork = nullptr;
    QPointer<QNetworkReply> coverReply;
    QHash<QString, LiveSession> sessions;
    Request inFlight = Request::None;
    PlaybackVersion version, lastDrag;
    QPointer<QScrollArea> panel;
    QPointer<QTextBrowser> nativeInfo;
    QPointer<QWidget> infoHome, nativeInfoSlot;
    QPointer<QVBoxLayout> infoHomeLayout;
    QMetaObject::Connection infoDocumentChanged, infoTextChanged, infoHorizontalRange;
    int nativeStretch = 0, nativeMinimumHeight = 0, nativeMaximumHeight = QWIDGETSIZE_MAX;
    Qt::Alignment nativeAlignment;
    Qt::ScrollBarPolicy nativeScrollPolicy = Qt::ScrollBarAsNeeded;
    QColor ink, accent, muted, rail, surface;
    QWidget* queuePanel = nullptr;
    DisclosureButton *infoButton = nullptr, *queueButton = nullptr;
    QComboBox* modeSelect = nullptr;
    QLabel *brand = nullptr, *title = nullptr, *sourceLabel = nullptr, *playbackStatus = nullptr;
    QLabel *artwork = nullptr, *queueSummary = nullptr;
    QPushButton* openSource = nullptr;
    QLabel *value = nullptr, *lengthLabel = nullptr, *result = nullptr;
    SeekSlider* slider = nullptr;
    SeekSlider* volume = nullptr;
    QLabel *volumeLabel = nullptr, *lyricsNow = nullptr, *lyricsNextLine = nullptr, *queueText = nullptr;
    QPushButton *previousButton = nullptr, *pauseButton = nullptr, *nextButton = nullptr, *lyricsButton = nullptr;
    QPushButton *yunTab = nullptr, *biliTab = nullptr, *playButton = nullptr, *addButton = nullptr;
    QPushButton *requestButton = nullptr, *randomButton = nullptr;
    QLineEdit* entry = nullptr;
    QHash<QByteArray, QString> drafts;
    QByteArray selectedSource{"yun"};
    QByteArray modeSource, confirmedMode, queueRevision;
    QJsonObject capabilities;
    QVector<QPair<int, QString>> lyricLines;
    int lyricNext = 0;
    bool lyricsOpen = false, lyricsReady = false, lyricsLoading = false;
    int duration = 0, position = 0;
    bool supported = false, paused = true, dragging = false, seeking = false, writable = false;
    bool hidInfo = false, infoInline = false;
};

SeekControl* control = nullptr;
}

const char* ts3plugin_name() { return "MusicPanel"; }
const char* ts3plugin_version() { return MUSIC_SEEK_VERSION; }
int ts3plugin_apiVersion() { return 26; }
const char* ts3plugin_author() { return "Plumess"; }
const char* ts3plugin_description() { return "Music controls on supported TeamSpeak bot profiles."; }
void ts3plugin_setFunctionPointers(const TS3Functions funcs) { sdk = funcs; }

int ts3plugin_init()
{
    if (!qApp || QThread::currentThread() != qApp->thread())
        return 1;
    control = new SeekControl;
    return 0;
}

void ts3plugin_shutdown()
{
    delete std::exchange(control, nullptr);
    pluginId.clear();
}

void ts3plugin_registerPluginID(const char* id) { pluginId = id; }
const char* ts3plugin_infoTitle() { return "MusicPanel"; }
void ts3plugin_freeMemory(void*) {}

void ts3plugin_infoData(uint64 connection, uint64 client, PluginItemType type, char** data)
{
    *data = nullptr;
    if (control)
        QMetaObject::invokeMethod(control, [connection, client, type] {
            control->select(connection, client, type);
        }, Qt::QueuedConnection);
}

void ts3plugin_onPluginCommandEvent(uint64 connection, const char* name, const char* command,
    anyID sender, const char*, const char* uid)
{
    if (control && QByteArray(name) == "music_seek") {
        QMetaObject::invokeMethod(control, [connection, sender, from = QByteArray(uid), data = QByteArray(command)] {
            control->reply(connection, sender, from, data);
        }, Qt::QueuedConnection);
    }
}

void ts3plugin_onConnectStatusChangeEvent(uint64 connection, int status, unsigned int)
{
    if (control && status == STATUS_DISCONNECTED)
        QMetaObject::invokeMethod(control, [connection] { control->disconnected(connection); }, Qt::QueuedConnection);
}

void ts3plugin_currentServerConnectionChanged(uint64)
{
    if (control)
        QMetaObject::invokeMethod(control, [] { control->reset(); }, Qt::QueuedConnection);
}
