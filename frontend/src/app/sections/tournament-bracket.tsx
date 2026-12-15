import { useTranslation } from 'react-i18next';

import * as OpenApi from '../../openapi';
import { toBracketViewModel } from '../bracket-adapter';
import { BigScreenLink } from '../components/big-screen';
import { BracketViewer } from '../components/bracket-viewer';
import { hasBracketView, isBracket, stageItemName, stageName, stageTypeName } from '../matches';
import { Surface, SurfaceHeading } from '../ui';

export function BracketSection({
  bigScreenPath,
  stages,
  stageItemsById,
}: {
  bigScreenPath?: string;
  stages: OpenApi.StageWithStageItems[];
  stageItemsById: Map<number, OpenApi.StageItemWithRounds>;
  tournamentId?: number;
}) {
  const { t } = useTranslation();
  const brackets = stages.flatMap((stage) =>
    stage.stage_items.filter(hasBracketView).map((stageItem) => ({ stage, stageItem })),
  );

  if (brackets.length === 0) return null;

  return (
    <Surface className="space-y-6">
      <SurfaceHeading
        actions={bigScreenPath ? <BigScreenLink to={bigScreenPath} /> : null}
        title={t('bracket.title', { count: brackets.length })}
      />
      {brackets.map(({ stage, stageItem }) => {
        const data = toBracketViewModel(stageItem, stageItemsById, t);

        return (
          <section
            className="scroll-mt-6 space-y-3"
            id={`stage-item-${stageItem.id}`}
            key={stageItem.id}
          >
            <div>
              <h3 className="text-lg font-semibold">{stageItemName(stageItem, t)}</h3>
              <p className="text-sm text-base-content/75">
                {stageName(stage, t)} · {stageTypeName(stageItem, t)} ·{' '}
                {t('common.teamCount', { count: stageItem.team_count })}
              </p>
            </div>
            {data ? (
              <BracketViewer data={data} />
            ) : (
              <p className="text-sm text-base-content/75">
                {isBracket(stageItem) ? t('bracket.pendingKnockout') : t('bracket.pendingSwiss')}
              </p>
            )}
          </section>
        );
      })}
    </Surface>
  );
}
