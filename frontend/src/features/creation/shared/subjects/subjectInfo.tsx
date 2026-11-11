import './subjectInfo.css';

type SubjectInfoItem = { label: string; value: string };

export function SubjectInfo({ name, metadata, sections }: {
  name: string;
  metadata: SubjectInfoItem[];
  sections: SubjectInfoItem[];
}) {
  return (
    <div className="subjectInfo">
      <h2>{name}</h2>
      {metadata.length > 0 && <dl className="subjectInfoMetadata">
        {metadata.map((field) => <div key={field.label}><dt>{field.label}</dt><dd>{field.value}</dd></div>)}
      </dl>}
      {sections.map((section) => <section key={section.label}>
        <h3>{section.label}</h3><p>{section.value}</p>
      </section>)}
    </div>
  );
}
