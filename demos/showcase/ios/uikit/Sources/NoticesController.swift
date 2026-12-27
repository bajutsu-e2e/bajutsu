import UIKit

/// Tab: Notices (SPEC §5.5). A plain vertical list of 50 static notices — intentionally longer
/// than one screen, so the bottom rows start off-screen and reaching `notice.row.50` is the
/// canonical scroll-to-element target. Tapping a row pushes Notice Detail.
///
/// A collection view, not a table view: a table lists every row in the accessibility tree,
/// off-screen ones included, so the scenarios' off-screen assertions could never hold (SPEC §5.5).
final class NoticesController: UICollectionViewController {
    private let model: AppModel
    private var notices: [Notice] { model.notices }

    private let rowRegistration = UICollectionView.CellRegistration<UICollectionViewListCell, Notice> {
        cell, _, notice in
        var content = cell.defaultContentConfiguration()
        content.text = notice.title
        cell.contentConfiguration = content
        cell.accessories = [.disclosureIndicator()]
        cell.accessibilityID("notice.row.\(notice.id)")  // data-derived, unique per row
    }

    init(model: AppModel) {
        self.model = model
        let list = UICollectionLayoutListConfiguration(appearance: .insetGrouped)
        super.init(collectionViewLayout: UICollectionViewCompositionalLayout.list(using: list))
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "Notices"
        // Only on-screen rows belong in the tree (SPEC §5.5); prefetching would build cells past
        // the viewport, leaving what the tree holds to UIKit's heuristic.
        collectionView.isPrefetchingEnabled = false
    }

    override func collectionView(_ collectionView: UICollectionView, numberOfItemsInSection section: Int) -> Int {
        notices.count
    }

    override func collectionView(
        _ collectionView: UICollectionView, cellForItemAt indexPath: IndexPath
    ) -> UICollectionViewCell {
        collectionView.dequeueConfiguredReusableCell(
            using: rowRegistration, for: indexPath, item: notices[indexPath.item])
    }

    override func collectionView(_ collectionView: UICollectionView, didSelectItemAt indexPath: IndexPath) {
        collectionView.deselectItem(at: indexPath, animated: !model.animationsDisabled)
        let notice = notices[indexPath.item]
        navigationController?.pushViewController(
            NoticeDetailController(notice: notice), animated: !model.animationsDisabled)
    }
}

/// Notice Detail (SPEC §5.5) — pushed from the Notices list or via …://notice/<id>.
/// Shows the notice's title and body; the system back button pops the stack.
final class NoticeDetailController: UIViewController {
    private let notice: Notice

    init(notice: Notice) {
        self.notice = notice
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func viewDidLoad() {
        super.viewDidLoad()
        title = notice.title
        navigationItem.largeTitleDisplayMode = .never  // inline title, like the SwiftUI detail
        // The standard system back button pops back; the backend drives it by its built-in id `BackButton`.

        let titleLabel = UILabel()
        titleLabel.text = notice.title
        titleLabel.font = .preferredFont(forTextStyle: .title2)
        titleLabel.numberOfLines = 0
        titleLabel.accessibilityID("notice.detail.title")

        let bodyLabel = UILabel()
        bodyLabel.text = notice.body
        bodyLabel.textColor = .secondaryLabel
        bodyLabel.numberOfLines = 0
        bodyLabel.accessibilityID("notice.detail.body")

        // A grouped form mirroring the SwiftUI Notice Detail.
        installGroupedForm([makeSectionCard([titleLabel, bodyLabel])])
    }
}
