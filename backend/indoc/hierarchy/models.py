from sqlalchemy import Column, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from indoc.core.database import Base


class Ambiente(Base):
    __tablename__ = "ambientes"
    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    # Sigla usada na codificação documental (FASE 6). Vazio: o gerador deriva
    # uma sigla determinística do nome.
    codigo = Column(String(30), nullable=True)
    areas = relationship("Area", back_populates="ambiente", cascade="all, delete-orphan")


class Area(Base):
    __tablename__ = "areas"
    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    codigo = Column(String(30), nullable=True)
    ambiente_id = Column(Integer, ForeignKey("ambientes.id"), nullable=False)
    ambiente = relationship("Ambiente", back_populates="areas")
    projetos = relationship("Projeto", back_populates="area", cascade="all, delete-orphan")


class Projeto(Base):
    __tablename__ = "projetos"
    id = Column(Integer, primary_key=True)
    nome = Column(String(200), nullable=False)
    codigo = Column(String(30), nullable=True)
    area_id = Column(Integer, ForeignKey("areas.id"), nullable=False)
    # Esquema de rótulo das revisões deste projeto (FASE 7): um_based,
    # numerico, alfabetico ou preliminar. NULL usa o padrão da aplicação.
    esquema_revisao = Column(String(20), nullable=True)
    area = relationship("Area", back_populates="projetos")
