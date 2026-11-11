from short_drama.service.projects.management.project import ProjectService


def new_workbench(session):
    return ProjectService(session).create_project({"name": "手工作品"})
